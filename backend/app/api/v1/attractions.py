"""Attraction API v1 (spec 5.2)."""


from fastapi import APIRouter, HTTPException

from app.schemas.attraction import (
    AttractionDetailResponse,
    AttractionSearchRequest,
    AttractionSearchResponse,
    FilterOptionsResponse,
)
from app.services.attraction_service import AttractionService

router = APIRouter()
_svc = AttractionService()


@router.get("", response_model=AttractionSearchResponse)
async def search_attractions(
    city: str | None = None,
    district: str | None = None,
    category: str | None = None,
    keyword: str | None = None,
    has_coordinates: bool | None = None,
    limit: int = 20,
    offset: int = 0,
):
    """搜尋景點（支援縣市/行政區/類別/關鍵字篩選與分頁）"""
    req = AttractionSearchRequest(
        city=city,
        district=district,
        category=category,
        keyword=keyword,
        has_coordinates=has_coordinates,
        limit=limit,
        offset=offset,
    )
    return _svc.search(req)


@router.get("/filters", response_model=FilterOptionsResponse)
async def get_filter_options():
    """取得篩選條件選項（縣市、類別、行政區）"""
    return _svc.filter_options()


@router.get("/{attraction_id}", response_model=AttractionDetailResponse)
async def get_attraction_detail(attraction_id: str):
    """取得單一景點詳情"""
    attraction = _svc.get_by_id(attraction_id)
    if not attraction:
        raise HTTPException(status_code=404, detail="景點不存在")
    return AttractionDetailResponse(attraction=attraction)
