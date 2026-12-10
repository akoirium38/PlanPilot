"""Every error uses {"error": {"code", "message", "details?"}} (docs/api-design.md)."""

import pytest
from pydantic import BaseModel

from app.errors import ApiError


class _Body(BaseModel):
    name: str
    deadline: str


@pytest.fixture
def app_with_test_routes(app):
    @app.get("/test/api-error")
    async def raise_api_error():
        raise ApiError(409, "PLAN_EXISTS", "A plan already exists.", [{"field": "plan"}])

    @app.post("/test/validate")
    async def validate(body: _Body):
        return body

    @app.get("/test/crash")
    async def crash():
        raise RuntimeError("secret internal detail")

    return app


@pytest.fixture
def test_client(app_with_test_routes):
    from fastapi.testclient import TestClient

    return TestClient(app_with_test_routes, raise_server_exceptions=False)


def test_api_error_uses_shared_shape(test_client):
    response = test_client.get("/test/api-error")

    assert response.status_code == 409
    assert response.json() == {
        "error": {
            "code": "PLAN_EXISTS",
            "message": "A plan already exists.",
            "details": [{"field": "plan"}],
        }
    }


def test_unknown_route_is_404_not_found(test_client):
    response = test_client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_wrong_method_is_405(test_client):
    response = test_client.post("/api/v1/health")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "METHOD_NOT_ALLOWED"


def test_validation_error_lists_fields(test_client):
    response = test_client.post("/test/validate", json={"name": "PlanPilot"})

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "INVALID_INPUT"
    assert error["details"][0]["field"] == "deadline"
    assert error["details"][0]["issue"] == "missing"


def test_invalid_json_body_is_422(test_client):
    response = test_client.post(
        "/test/validate", content=b"{not json", headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_INPUT"


def test_crash_returns_500_without_internal_details(test_client):
    response = test_client.get("/test/crash")

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "INTERNAL_ERROR"
    assert "secret internal detail" not in response.text
    assert response.headers.get("X-Request-Id")
