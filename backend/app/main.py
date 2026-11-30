import asyncio
import re
import os
import hashlib
import hmac
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from .background_processing import background_config
from .database import get_auth_database_connection
from .application_users_schema import verify_application_users_schema
from .services.application_auth_configuration import require_auth_configuration
from .routes.accounts import router as accounts_router
from .routes.ai import router as ai_router
from .routes.auth import get_user_from_token, require_user, router as auth_router, user_has_module
from .routes.client_users import router as client_users_router
from .routes.company_financials import router as company_financials_router
from .routes.employee_productivity import router as employee_productivity_router
from .routes.economic_indicators import router as economic_indicators_router
from .routes.marketing import router as marketing_router
from .routes.metrics import router as metrics_router
from .routes.maintenance import router as maintenance_router
from .routes.organizations import router as organizations_router
from .routes.quickbooks import router as quickbooks_router
from .routes.software_subscriptions import router as software_subscriptions_router
from .routes.surveys import router as surveys_router

from .services.newsletter import run_snapshot_scheduler


@asynccontextmanager
async def lifespan(app):
    from .refresh_limits import RefreshLimits
    RefreshLimits.from_env()
    from .services.report_refresh_registry import SPECS, freshness_seconds
    for kind in SPECS:
        freshness_seconds(kind)
    processing = background_config()  # Fail startup on invalid policy before any work.
    configuration = require_auth_configuration(os.environ)
    def verify_auth():
        with get_auth_database_connection() as connection:
            from .workers.report_refresh_schema import verify as verify_report_schema
            verify_report_schema(connection)
            verify_application_users_schema(connection, expected_schema=os.getenv("AUTH_DATABASE_SCHEMA", "public"))
            marker = connection.execute("SELECT signing_key_digest FROM application_auth_bootstrap WHERE singleton=1").fetchone()
            if marker and not hmac.compare_digest(marker["signing_key_digest"], hashlib.sha256(configuration.secret_key.encode()).hexdigest()):
                raise RuntimeError("Authentication signing configuration does not match bootstrap")
    await asyncio.to_thread(verify_auth)
    newsletter_task = asyncio.create_task(run_snapshot_scheduler()) if processing.newsletter_scheduler else None
    try:
        yield
    finally:
        from .services.report_refresh import shutdown
        await shutdown()
        if newsletter_task is not None:
            newsletter_task.cancel()
            with suppress(asyncio.CancelledError):
                await newsletter_task


app = FastAPI(lifespan=lifespan)

MODULE_PATH_RULES = [
    ("prospecting", ("/pe-clients", "/pe-qualified-leads", "/marketing-lists", "/organizations", "/users")),
    ("management", ("/management", "/economic-indicators", "/company-financials", "/marketing", "/productivity", "/employee-productivity", "/software-subscriptions", "/surveys", "/ai")),
    ("main", ("/metrics", "/accounts", "/maintenance")),
]



@app.middleware("http")
async def enforce_module_access(request, call_next):
    path = request.url.path

    if request.method == "OPTIONS" or path == "/" or path.startswith("/auth"):
        return await call_next(request)

    # Only this POST route has its own fail-closed machine authentication.
    # Requests presenting user credentials still follow the normal module checks.
    if (
        request.method == "POST"
        and re.fullmatch(r"/accounts/enrich-one/[^/]+", path)
        and not request.headers.get("authorization")
    ):
        return await call_next(request)

    required_module = next(
        (module for module, prefixes in MODULE_PATH_RULES if any(path.startswith(prefix) for prefix in prefixes)),
        None,
    )

    if required_module is None:
        return await call_next(request)

    authorization = request.headers.get("authorization", "")
    scheme, _, token = authorization.partition(" ")

    if scheme.lower() != "bearer" or not token:
        return JSONResponse(status_code=401, content={"detail": "Missing token"})

    try:
        user = await run_in_threadpool(get_user_from_token, token)
    except Exception as exc:
        status_code = getattr(exc, "status_code", 401)
        detail = getattr(exc, "detail", "Invalid token")
        return JSONResponse(status_code=status_code, content={"detail": detail})

    if not user_has_module(user, required_module):
        return JSONResponse(status_code=403, content={"detail": "Module access required"})

    request.state.authenticated_user = user
    return await call_next(request)

# Register CORS last so it wraps authentication rejections as well as route responses.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "https://camoin360.vercel.app",
        "https://camoin360.com",
        "https://www.camoin360.com",
    ],
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(accounts_router)
app.include_router(ai_router)
app.include_router(auth_router)
app.include_router(client_users_router)
app.include_router(company_financials_router)
app.include_router(employee_productivity_router)
app.include_router(economic_indicators_router)
app.include_router(marketing_router)
app.include_router(metrics_router)
app.include_router(maintenance_router)
app.include_router(organizations_router)
app.include_router(quickbooks_router)
app.include_router(software_subscriptions_router)
app.include_router(surveys_router)


@app.get("/refresh-status/{report_key}")
async def report_status(report_key: str, execution_id: str | None = None, _user=Depends(require_user)):
    from .services.report_refresh import status
    from .refresh_limits import RefreshBudget, RefreshLimits, execution_budget
    limits=RefreshLimits.from_env()
    try:
        with execution_budget(RefreshBudget(limits,deadline=__import__("time").monotonic()+limits.sync_timeout_seconds)):
            result=await asyncio.wait_for(status(report_key, execution_id, _user), timeout=limits.sync_timeout_seconds)
    except asyncio.TimeoutError:
        raise HTTPException(504, 'Refresh status deadline reached; saved data is retained.') from None
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, 'Refresh status is temporarily unavailable; saved data is retained.') from None
    return JSONResponse(result, headers={"Cache-Control": "private, no-store"})


@app.get("/processing-config")
async def processing_settings(_user=Depends(require_user)):
    return background_config().public_settings()


@app.get("/")
def root():
    return {"message": "Enrichment Service Running"}
