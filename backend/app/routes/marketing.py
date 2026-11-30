from ..services.report_refresh import managed_report
from datetime import date, datetime, timezone
from typing import Annotated, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from starlette.concurrency import run_in_threadpool

from ..background_processing import automatic_refresh_allowed, background_config
from .auth import require_user
from ..services.dynamics import (
    get_contract_backlog_metrics,
    get_project_creation_metrics,
    get_rfp_success_rate_metrics,
    get_sales_outlook_metrics,
    get_sales_outlook_rfp_metrics,
    get_service_line_financial_metrics,
    get_website_visit_metrics,
    refresh_website_visit_metrics_cache,
)
from ..services.harvest import get_employee_weekly_hours, run_employee_weekly_hours_refresh
from ..services.service_line_metrics import (
    get_service_line_marketing_metrics,
    refresh_service_line_marketing_metrics_cache,
)
from ..services.search_console import (
    get_search_console_metrics,
    refresh_search_console_metrics_cache,
)

from ..services.newsletter import get_newsletter_metrics

router = APIRouter()


@router.get("/marketing/newsletter-subscribers")
@managed_report("newsletter")
async def fetch_newsletter_subscribers(refresh: bool = False, _user=Depends(require_user)):
    return await get_newsletter_metrics(manual=True) if refresh else await get_newsletter_metrics()



def _sync_is_ready_to_retry(sync: dict) -> bool:
    if sync.get("status") not in {"error", "syncing"} or not sync.get("last_started_at"):
        return False
    try:
        started_at = datetime.fromisoformat(str(sync["last_started_at"]).replace("Z", "+00:00"))
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - started_at).total_seconds() >= 300
    except ValueError:
        return True


@router.get("/marketing/seo-results")
@managed_report("seo")
async def fetch_search_console_metrics(
    background_tasks: BackgroundTasks,
    range: str = Query("since_2022"),
    refresh: bool = Query(False),
    _user=Depends(require_user),
):
    try:
        result = get_search_console_metrics(range)
        if refresh and (not automatic_refresh_allowed() or not background_config().frontend_polling):
            if result["sync"]["status"] == "syncing":
                return result
            # An intentional refresh completes without periodic progress polling.
            await refresh_search_console_metrics_cache()
            return get_search_console_metrics(range)
        sync = result["sync"]
        should_refresh = (
            refresh and sync["status"] != "syncing"
        ) or (
            sync["is_stale"]
            and (sync["status"] == "idle" or _sync_is_ready_to_retry(sync))
        )
        if should_refresh and automatic_refresh_allowed(refresh):
            background_tasks.add_task(refresh_search_console_metrics_cache)
            result["sync"] = {**sync, "status": "syncing"}
        return result
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Unable to load Search Console metrics: {exc}",
        ) from exc


@router.get("/marketing/website-visits")
@managed_report("website")
async def fetch_website_visit_metrics(
    background_tasks: BackgroundTasks,
    range: str = Query("since_2022"),
    refresh: bool = Query(False),
    _user=Depends(require_user),
):
    try:
        result = get_website_visit_metrics(range)
        if refresh and (not automatic_refresh_allowed() or not background_config().frontend_polling):
            if result["sync"]["status"] == "syncing":
                return result
            # An intentional refresh completes without periodic progress polling.
            await refresh_website_visit_metrics_cache(range, force_refresh=True)
            return get_website_visit_metrics(range)
        if automatic_refresh_allowed(refresh) and (refresh or (
            result["sync"]["is_stale"]
            and (result["sync"]["status"] == "idle" or _sync_is_ready_to_retry(result["sync"]))
        )):
            background_tasks.add_task(refresh_website_visit_metrics_cache, range, **({"force_refresh": True} if refresh else {}))
            result["sync"] = {**result["sync"], "status": "syncing"}
        return result
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Unable to load website visit metrics from Dynamics: {exc}",
        ) from exc


@router.get("/marketing/service-line-metrics")
@managed_report("service_marketing")
async def fetch_service_line_marketing_metrics(
    background_tasks: BackgroundTasks,
    refresh: bool = Query(False),
    _user=Depends(require_user),
):
    try:
        result = get_service_line_marketing_metrics()
        if refresh and (not automatic_refresh_allowed() or not background_config().frontend_polling):
            if result["sync"]["status"] == "syncing":
                return result
            # An intentional refresh completes without periodic progress polling.
            await refresh_service_line_marketing_metrics_cache()
            return get_service_line_marketing_metrics()
        if automatic_refresh_allowed(refresh) and result["sync"]["status"] != "syncing" and (refresh or result["sync"]["is_stale"]):
            background_tasks.add_task(refresh_service_line_marketing_metrics_cache)
            result["sync"] = {**result["sync"], "status": "syncing"}
        return result
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Unable to load service line marketing metrics: {exc}",
        ) from exc


@router.get("/productivity/projects")
@managed_report("projects")
async def fetch_project_creation_metrics(refresh: bool = False, _user=Depends(require_user)):
    try:
        return await get_project_creation_metrics(force_refresh=True) if refresh else await get_project_creation_metrics()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Unable to load project metrics from Dynamics: {exc}",
        ) from exc


@router.get("/management/rfp-success-rate")
@managed_report("rfp")
async def fetch_rfp_success_rate(refresh: bool = False, _user=Depends(require_user)):
    try:
        return await get_rfp_success_rate_metrics(force_refresh=True) if refresh else await get_rfp_success_rate_metrics()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Unable to load RFP success rates from Dynamics: {exc}",
        ) from exc


@router.get("/management/service-line-financials")
@managed_report("service_financials")
async def fetch_service_line_financials(refresh: bool = False, _user=Depends(require_user)):
    try:
        return await get_service_line_financial_metrics(force_refresh=True) if refresh else await get_service_line_financial_metrics()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Unable to load service-line financials from Dynamics: {exc}",
        ) from exc


@router.get("/management/sales-outlook")
@managed_report("sales")
async def fetch_sales_outlook(refresh: bool = False, _user=Depends(require_user)):
    try:
        return await get_sales_outlook_metrics(force_refresh=True) if refresh else await get_sales_outlook_metrics()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Unable to load sales outlook from Dynamics: {exc}",
        ) from exc


@router.get("/management/sales-outlook-rfp")
@managed_report("sales_rfp")
async def fetch_sales_outlook_rfp(refresh: bool = False, _user=Depends(require_user)):
    try:
        return await get_sales_outlook_rfp_metrics(force_refresh=True) if refresh else await get_sales_outlook_rfp_metrics()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Unable to load RFP sales outlook from Dynamics: {exc}",
        ) from exc


@router.get("/management/contract-backlog")
@managed_report("backlog")
async def fetch_contract_backlog(refresh: bool = False, _user=Depends(require_user)):
    try:
        return await get_contract_backlog_metrics(force_refresh=True) if refresh else await get_contract_backlog_metrics()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Unable to load contract backlog from Dynamics: {exc}",
        ) from exc


@router.get("/productivity/employee-hours")
@managed_report("employee")
async def fetch_employee_weekly_hours(
    background_tasks: BackgroundTasks,
    year: Optional[int] = Query(None, ge=2000, le=2100),
    month: Optional[int] = Query(None, ge=1, le=12),
    refresh: bool = Query(False),
    quarter: Annotated[Optional[int], Query(ge=1, le=4)] = None,
    start_date: date | None = None,
    end_date: date | None = None,
    _user=Depends(require_user),
):
    reporting_filters = {key: value for key, value in {
        "quarter": quarter,
        "start_date": start_date.isoformat() if start_date else None,
        "end_date": end_date.isoformat() if end_date else None,
    }.items() if value is not None}
    if month and not year:
        # Apply recurring month selections across all years.
        reporting_filters["quarter"] = quarter or (month - 1) // 3 + 1
    kwargs = {"reporting_filters": reporting_filters} if reporting_filters else {}
    try:
        if refresh and (not automatic_refresh_allowed() or not background_config().frontend_polling):
            await run_in_threadpool(run_employee_weekly_hours_refresh, year, month, **kwargs)
            return await run_in_threadpool(get_employee_weekly_hours, year=year, month=month, **kwargs)
        result = await run_in_threadpool(get_employee_weekly_hours, year=year, month=month, **kwargs)
        sync_status = result["sync"]["status"]
        if automatic_refresh_allowed(refresh) and sync_status != "syncing" and (refresh or (sync_status == "idle" and result["sync"]["is_stale"])):
            background_tasks.add_task(run_employee_weekly_hours_refresh, year, month, **kwargs)
            result["sync"] = {**result["sync"], "status": "syncing", "last_error": ""}
        return result
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Unable to load employee hours from Harvest: {exc}",
        ) from exc
