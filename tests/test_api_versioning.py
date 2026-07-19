from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient


def test_api_v1_and_api_alias_mount_same_notebooks_router():
    from api.main import app

    client = TestClient(app)
    rows = [
        {
            "id": "notebook:abc",
            "name": "Research",
            "description": "Papers",
            "archived": False,
            "created": "2026-07-03T00:00:00Z",
            "updated": "2026-07-03T00:00:00Z",
            "source_count": 0,
            "note_count": 0,
        }
    ]

    with patch("api.routers.notebooks.repo_query", new_callable=AsyncMock) as mock_query:
        mock_query.return_value = rows
        v1_response = client.get("/api/v1/notebooks")
        alias_response = client.get("/api/notebooks")

    assert v1_response.status_code == 200
    assert alias_response.status_code == 200
    assert v1_response.json() == alias_response.json() == rows


def test_chat_routes_are_mounted_on_both_prefixes():
    """WO-W1 re-heads Word: chat is reachable again, on v1 and the alias.

    Reverses the WO-B1 decapitation assertion that these routes stay 404.
    """
    from api.main import app

    paths = {route.path for route in app.routes}

    assert "/api/v1/chat/sessions" in paths
    assert "/api/chat/sessions" in paths
    assert "/api/v1/chat/execute" in paths
    assert "/api/v1/sources/{source_id}/chat/sessions" in paths
