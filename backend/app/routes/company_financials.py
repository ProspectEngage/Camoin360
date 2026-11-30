from ..services.report_refresh import managed_report
import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query, status
from httpx import HTTPError

from .auth import require_user
from ..services.quickbooks import (
    QuickBooksConfigurationError,
    QuickBooksConnectionRequiredError,
    get_company_financials,
)

router = APIRouter()


@router.get("/company-financials")
@managed_report("financials")
async def fetch_company_financials(
    refresh: bool = Query(False),
    user=Depends(require_user),
):
    try:
        return await get_company_financials(user=user, force_refresh=refresh)
    except QuickBooksConnectionRequiredError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except QuickBooksConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except (HTTPError, asyncio.TimeoutError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Unable to load QuickBooks company financials: {exc}",
        ) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unable to prepare company financials: {exc}",
        ) from exc
