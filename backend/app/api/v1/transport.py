"""Transport API v1."""

from fastapi import APIRouter, HTTPException

from app.schemas.transport import TransportRequest, TransportResponse
from app.services.transport_service import TransportService

router = APIRouter()
_svc = TransportService()


@router.post("/route", response_model=TransportResponse)
async def get_route(req: TransportRequest):
    """查詢兩地道路路線（OSRM，預設 driving）"""
    try:
        return await _svc.get_route(req)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"路線查詢失敗：{exc}") from exc
