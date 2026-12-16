"""Tests for the attraction service and API (spec Section 5)."""

from app.schemas.attraction import AttractionSearchRequest
from app.services.attraction_service import AttractionService


def test_search_taipei_returns_results():
    svc = AttractionService()
    req = AttractionSearchRequest(city="Taipei", limit=5)
    resp = svc.search(req)
    assert resp.pagination.total > 0
    assert len(resp.items) <= 5
    for a in resp.items:
        assert a.city == "臺北市"


def test_search_english_city_normalizes():
    svc = AttractionService()
    resp = svc.search(AttractionSearchRequest(city="Taipei", limit=1))
    assert resp.pagination.total > 0


def test_category_filter():
    svc = AttractionService()
    all_resp = svc.search(AttractionSearchRequest(city="Taipei", category="", limit=50))
    # Use a category that exists in the new 27-category system
    culture_resp = svc.search(
        AttractionSearchRequest(city="Taipei", category="文化資產類", limit=50)
    )
    assert culture_resp.pagination.total <= all_resp.pagination.total
    for a in culture_resp.items:
        assert a.category == "文化資產類" or "文化資產類" in (a.categories or [])


def test_get_by_id_and_missing():
    svc = AttractionService()
    resp = svc.search(AttractionSearchRequest(city="Taipei", limit=1))
    assert resp.pagination.total > 0
    first_id = resp.items[0].id
    found = svc.get_by_id(first_id)
    assert found is not None
    assert found.id == first_id
    assert svc.get_by_id("does_not_exist") is None


def test_filter_options():
    svc = AttractionService()
    opts = svc.filter_options()
    assert "臺北市" in opts.cities
    assert "文化資產類" in opts.categories
    assert len(opts.districts) > 0


def test_pagination():
    svc = AttractionService()
    page1 = svc.search(AttractionSearchRequest(city="Taipei", limit=2, offset=0))
    page2 = svc.search(AttractionSearchRequest(city="Taipei", limit=2, offset=2))
    assert page1.pagination.total == page2.pagination.total
    assert [a.id for a in page1.items] != [a.id for a in page2.items]
