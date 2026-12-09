from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.v1.routes.health import router


def test_health_route_supports_get_and_head() -> None:
    app = FastAPI()
    app.include_router(router)

    with TestClient(app) as client:
        get_response = client.get("/health")
        head_response = client.head("/health")

    assert get_response.status_code == 200
    assert get_response.json() == {"status": "ok", "version": "0.1.0"}
    assert head_response.status_code == 200
    assert not head_response.content
