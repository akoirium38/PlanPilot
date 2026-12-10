"""Invite endpoints (3.3 / workflow 2.3) with a fake user and fake Supabase."""

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from postgrest.exceptions import APIError

from app.api.v1 import invites as invites_module
from app.api.v1.invites import invite_state
from app.auth import CurrentUser, current_user
from tests.fakes import FakeDb

PROJECT = str(uuid.uuid4())
MEMBER = str(uuid.uuid4())
INVITE = str(uuid.uuid4())
EXPIRES = "2026-12-17T10:00:00+00:00"


def db_error(message: str, details: str | None = None) -> APIError:
    return APIError({"code": "P0001", "message": message, "details": details})


@pytest.fixture
def db():
    return FakeDb(
        {
            "project_members": [{"role": "leader"}],
            "rpc:create_invite": {"invite_id": INVITE, "expires_at": EXPIRES},
            "rpc:accept_invite": {"project_id": PROJECT, "already_member": False},
        }
    )


@pytest.fixture
def client(app, db, monkeypatch):
    app.dependency_overrides[current_user] = lambda: CurrentUser("user-1", "lan@x.com", "jwt")
    monkeypatch.setattr(invites_module, "user_client", lambda jwt: db)
    return TestClient(app, raise_server_exceptions=False)


def _error(response) -> dict:
    return response.json()["error"]


def _invite(client, email="Binh@X.com"):
    return client.post(f"/api/v1/projects/{PROJECT}/members/{MEMBER}/invite", json={"email": email})


# --- Create (2.3 A) ----------------------------------------------------------------


def test_create_invite_returns_a_link_and_stores_only_the_hash(client, db):
    response = _invite(client)

    assert response.status_code == 201
    body = response.json()
    assert body["invite_id"] == INVITE
    assert body["invite_url"].startswith("http://localhost:3000/invite/")
    token = body["invite_url"].rsplit("/", 1)[1]
    assert len(token) >= 40

    params = db.calls("rpc:create_invite")[0].payload
    assert params == {
        "p_project_id": PROJECT,
        "p_member_id": MEMBER,
        "p_email": "binh@x.com",  # lowercased
        "p_token_hash": hashlib.sha256(token.encode()).hexdigest(),
    }
    assert token not in str(params)


@pytest.mark.parametrize("email", ["minh@planpilot.test", "  Binh@Uni.Edu.VN "])
def test_any_address_supabase_accepts_is_allowed(client, db, email):
    # EmailStr would refuse .test, but Supabase Auth lets such users sign up.
    response = _invite(client, email)

    assert response.status_code == 201
    assert db.calls("rpc:create_invite")[0].payload["p_email"] == email.strip().lower()


def test_each_invite_gets_a_new_token(client):
    first = _invite(client).json()["invite_url"]
    second = _invite(client).json()["invite_url"]

    assert first != second


@pytest.mark.parametrize("role", ["co_lead"])
def test_co_lead_can_invite(client, db, role):
    db.routes["project_members"] = [{"role": role}]

    assert _invite(client).status_code == 201


@pytest.mark.parametrize(
    ("members", "code"),
    [([{"role": "member"}], "EDITOR_ONLY"), ([], "NOT_A_PROJECT_MEMBER")],
)
def test_only_editors_can_invite(client, db, members, code):
    db.routes["project_members"] = members

    response = _invite(client)

    assert response.status_code == 403
    assert _error(response)["code"] == code
    assert db.calls("rpc:create_invite") == []


@pytest.mark.parametrize("email", ["", "not-an-email", "a@", "@x.com", "a b@x.com", "a@x"])
def test_bad_email_is_422(client, db, email):
    response = _invite(client, email)

    assert response.status_code == 422
    assert _error(response)["details"][0]["field"] == "email"
    assert db.calls("rpc:create_invite") == []


def test_bad_ids_are_422(client):
    response = client.post(
        "/api/v1/projects/nope/members/also-nope/invite", json={"email": "a@b.co"}
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("db_code", "status"),
    [
        ("MEMBER_NOT_FOUND", 404),
        ("MEMBER_ALREADY_JOINED", 409),  # 2.3 A E3
        ("EMAIL_IN_PROJECT", 409),  # 2.3 A E4
        ("INVALID_EMAIL", 422),
        ("EDITOR_ONLY", 403),  # demoted between the API check and the database
    ],
)
def test_create_errors_from_the_database(client, db, db_code, status):
    db.routes["rpc:create_invite"] = db_error(db_code)

    response = _invite(client)

    assert response.status_code == status
    assert _error(response)["code"] == db_code


def test_two_invites_at_once_is_a_conflict(client, db):
    db.routes["rpc:create_invite"] = APIError({"code": "23505", "message": "duplicate key"})

    response = _invite(client)

    assert response.status_code == 409
    assert _error(response)["code"] == "CONFLICT"


# --- List ---------------------------------------------------------------------------


def test_list_shows_state_and_never_tokens(client, db):
    past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    row = {
        "member_id": MEMBER,
        "email": "binh@x.com",
        "created_at": "2026-12-10T00:00:00+00:00",
        "accepted_at": None,
    }
    db.routes["invites"] = [
        {**row, "id": "1", "status": "pending", "expires_at": future},
        {**row, "id": "2", "status": "pending", "expires_at": past},
        {**row, "id": "3", "status": "revoked", "expires_at": past},
    ]

    response = client.get(f"/api/v1/projects/{PROJECT}/invites")

    assert response.status_code == 200
    assert [i["state"] for i in response.json()] == ["pending", "expired", "revoked"]
    assert "token" not in response.text


def test_members_cannot_list_invites(client, db):
    db.routes["project_members"] = [{"role": "member"}]

    assert client.get(f"/api/v1/projects/{PROJECT}/invites").status_code == 403


@pytest.mark.parametrize(
    ("status_value", "expires_in", "expected"),
    [
        ("pending", 1, "pending"),
        ("pending", -1, "expired"),
        ("accepted", -1, "accepted"),
        ("revoked", 1, "revoked"),
    ],
)
def test_invite_state(status_value, expires_in, expected):
    now = datetime.now(UTC)

    assert invite_state(status_value, now + timedelta(days=expires_in), now) == expected


# --- Revoke -------------------------------------------------------------------------


def _revoke(client):
    return client.delete(f"/api/v1/projects/{PROJECT}/invites/{INVITE}")


def test_revoke_pending_invite(client, db):
    db.routes["invites"] = [{"id": INVITE}]

    response = _revoke(client)

    assert response.status_code == 204
    update = db.calls("invites")[0]
    assert update.operation == "update" and update.payload == {"status": "revoked"}
    assert update.filters == {"id": INVITE, "project_id": PROJECT, "status": "pending"}


def test_revoke_unknown_invite_is_404(client, db):
    db.routes["invites"] = []

    response = _revoke(client)

    assert response.status_code == 404
    assert _error(response)["code"] == "INVITE_NOT_FOUND"


def test_revoke_used_invite_is_409(client, db):
    db.routes["invites"] = lambda q: [] if q.operation == "update" else [{"status": "accepted"}]

    response = _revoke(client)

    assert response.status_code == 409
    assert _error(response)["code"] == "INVITE_NOT_PENDING"


# --- Accept (2.3 B) -----------------------------------------------------------------


def _accept(client, token="tok"):
    return client.post("/api/v1/invites/accept", json={"token": token})


def test_accept_invite(client, db):
    response = _accept(client, "  tok  ")

    assert response.status_code == 200
    assert response.json() == {"project_id": PROJECT, "already_member": False}
    assert db.calls("rpc:accept_invite")[0].payload == {"p_token": "tok"}


@pytest.mark.parametrize(
    ("db_code", "status"),
    [
        ("INVITE_NOT_FOUND", 404),  # E1
        ("INVITE_NO_LONGER_VALID", 410),  # E2
        ("INVITE_EXPIRED", 410),  # E3
        ("MEMBER_ALREADY_JOINED", 409),
    ],
)
def test_accept_errors(client, db, db_code, status):
    db.routes["rpc:accept_invite"] = db_error(db_code)

    response = _accept(client)

    assert response.status_code == status
    assert _error(response)["code"] == db_code


def test_wrong_email_shows_the_masked_invited_address(client, db):
    db.routes["rpc:accept_invite"] = db_error("INVITE_EMAIL_MISMATCH", "b***@x.com")

    response = _accept(client)

    assert response.status_code == 403
    error = _error(response)
    assert error["code"] == "INVITE_EMAIL_MISMATCH"
    assert error["details"] == [{"field": "email", "invited_email": "b***@x.com"}]


@pytest.mark.parametrize("token", ["", "   ", "x" * 201])
def test_bad_token_is_422(client, db, token):
    assert _accept(client, token).status_code == 422
    assert db.calls("rpc:accept_invite") == []


def test_accept_requires_login(app):
    response = TestClient(app).post("/api/v1/invites/accept", json={"token": "tok"})

    assert response.status_code == 401
    assert _error(response)["code"] == "AUTH_MISSING"
