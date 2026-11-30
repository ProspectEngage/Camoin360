from ..services.report_refresh import managed_report
from fastapi import APIRouter, Depends, HTTPException, status

from .auth import require_user
from ..services.surveys import get_completed_surveys

router = APIRouter(prefix="/surveys", tags=["surveys"])


@router.get("/completed")
@managed_report("surveys")
async def fetch_completed_surveys(refresh: bool = False, _user=Depends(require_user)):
    try:
        return await get_completed_surveys(force_refresh=True) if refresh else await get_completed_surveys()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Unable to load completed surveys from Dynamics: {exc}",
        ) from exc
