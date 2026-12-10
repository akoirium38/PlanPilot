def test_health_returns_ok(client):
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_needs_no_auth_header(client):
    response = client.get("/api/v1/health", headers={})

    assert response.status_code == 200


def test_every_response_has_a_request_id(client):
    first = client.get("/api/v1/health").headers["X-Request-Id"]
    second = client.get("/api/v1/health").headers["X-Request-Id"]

    assert first and second and first != second


def test_client_request_id_is_not_trusted(client):
    response = client.get("/api/v1/health", headers={"X-Request-Id": "attacker-chosen"})

    assert response.headers["X-Request-Id"] != "attacker-chosen"


def test_cors_allows_frontend_origin(client):
    response = client.options(
        "/api/v1/health",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"},
    )

    assert response.headers.get("access-control-allow-origin") == "http://localhost:3000"


def test_cors_blocks_other_origins(client):
    response = client.options(
        "/api/v1/health",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"},
    )

    assert "access-control-allow-origin" not in response.headers
