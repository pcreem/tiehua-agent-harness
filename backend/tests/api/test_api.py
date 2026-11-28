"""API tests using TestClient (spec Section 12)."""


ATTRACTION_ID = "Attraction_379000000A_000001"


def test_attractions_search(client):
    resp = client.get("/api/v1/attractions", params={"city": "Taipei", "limit": 3})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["pagination"]["total"] > 0
    assert len(data["items"]) <= 3
    assert data["items"][0]["city"] == "臺北市"


def test_attractions_filters(client):
    resp = client.get("/api/v1/attractions/filters")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "臺北市" in data["cities"]
    assert "nature" in data["categories"]


def test_attraction_detail(client):
    resp = client.get(f"/api/v1/attractions/{ATTRACTION_ID}")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["attraction"]["id"] == ATTRACTION_ID


def test_attraction_detail_not_found(client):
    resp = client.get("/api/v1/attractions/no_such_id")
    assert resp.status_code == 404


def test_conversation_crud(client):
    session_id = "test_session_1"
    # create
    resp = client.post(
        "/api/v1/conversations",
        json={"session_id": session_id, "title": "測試對話"},
    )
    assert resp.status_code == 200, resp.text
    conv = resp.json()
    assert conv["title"] == "測試對話"
    assert conv["session_id"] == session_id
    conv_id = conv["id"]

    # list
    resp = client.get(f"/api/v1/conversations?session_id={session_id}")
    assert resp.status_code == 200
    assert len(resp.json()) == 1

    # get
    resp = client.get(f"/api/v1/conversations/{conv_id}")
    assert resp.status_code == 200
    assert resp.json()["id"] == conv_id

    # delete
    resp = client.delete(f"/api/v1/conversations/{conv_id}")
    assert resp.status_code == 200
    resp = client.get(f"/api/v1/conversations/{conv_id}")
    assert resp.status_code == 404


def test_favorite_crud(client):
    session_id = "test_session_fav"
    resp = client.post(
        "/api/v1/favorites",
        json={"session_id": session_id, "attraction_id": ATTRACTION_ID},
    )
    assert resp.status_code == 200, resp.text
    fav = resp.json()
    assert fav["attraction_id"] == ATTRACTION_ID

    # list
    resp = client.get(f"/api/v1/favorites?session_id={session_id}")
    assert resp.status_code == 200
    assert len(resp.json()) == 1

    # duplicate add returns existing
    resp = client.post(
        "/api/v1/favorites",
        json={"session_id": session_id, "attraction_id": ATTRACTION_ID},
    )
    assert resp.status_code == 200
    resp = client.get(f"/api/v1/favorites?session_id={session_id}")
    assert len(resp.json()) == 1

    # remove
    resp = client.delete(
        f"/api/v1/favorites/{ATTRACTION_ID}", params={"session_id": session_id}
    )
    assert resp.status_code == 200
    resp = client.get(f"/api/v1/favorites?session_id={session_id}")
    assert resp.json() == []


def test_itinerary_crud(client):
    session_id = "test_session_itin"
    # create
    resp = client.post(
        "/api/v1/itineraries",
        json={"session_id": session_id, "title": "測試行程", "travel_date": "2026-12-01"},
    )
    assert resp.status_code == 200, resp.text
    itin = resp.json()
    itin_id = itin["id"]
    assert itin["title"] == "測試行程"

    # list
    resp = client.get(f"/api/v1/itineraries?session_id={session_id}")
    assert resp.status_code == 200
    assert len(resp.json()) == 1

    # add item
    resp = client.post(
        f"/api/v1/itineraries/{itin_id}/items",
        json={"attraction_id": ATTRACTION_ID, "sort_order": 1},
    )
    assert resp.status_code == 200, resp.text
    item = resp.json()
    assert item["attraction_id"] == ATTRACTION_ID

    # get detail includes items
    resp = client.get(f"/api/v1/itineraries/{itin_id}")
    assert resp.status_code == 200
    assert len(resp.json()["items"]) == 1

    # reorder
    resp = client.patch(
        f"/api/v1/itineraries/{itin_id}/items/reorder",
        json=[{"item_id": item["id"], "sort_order": 0}],
    )
    assert resp.status_code == 200

    # remove item
    resp = client.delete(f"/api/v1/itineraries/{itin_id}/items/{item['id']}")
    assert resp.status_code == 200
    resp = client.get(f"/api/v1/itineraries/{itin_id}")
    assert resp.json()["items"] == []

    # delete itinerary
    resp = client.delete(f"/api/v1/itineraries/{itin_id}")
    assert resp.status_code == 200


def test_agent_metrics(client):
    resp = client.get("/api/v1/agent/metrics")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_runs"] == 0
    assert "success_rate" in data
