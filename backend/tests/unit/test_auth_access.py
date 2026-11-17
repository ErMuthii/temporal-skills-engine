"""Synthetic session-state tests; no real Clerk credentials or user data."""

from types import SimpleNamespace

from fastapi.testclient import TestClient

from skillgap.api.main import app
from skillgap.api.routes.account import PreferenceInput
from skillgap.core.config import settings


def test_market_fails_closed_without_clerk_configuration(monkeypatch) -> None:
    monkeypatch.setattr(settings, "clerk_secret_key", None)
    monkeypatch.setattr(settings, "clerk_jwt_key", None)
    with TestClient(app) as client:
        assert client.get("/api/v1/market/corpora").status_code == 503
        assert client.get("/health").status_code == 200


def test_market_rejects_unsigned_request(monkeypatch) -> None:
    monkeypatch.setattr(settings, "clerk_jwt_key", "synthetic-public-key")
    monkeypatch.setattr(
        "skillgap.api.auth.authenticate_request",
        lambda *_: SimpleNamespace(is_signed_in=False, payload=None),
    )
    with TestClient(app) as client:
        assert client.get("/api/v1/market/corpora").status_code == 401


def test_signed_in_user_cannot_open_admin_api(monkeypatch) -> None:
    monkeypatch.setattr(settings, "clerk_jwt_key", "synthetic-public-key")
    monkeypatch.setattr(settings, "admin_clerk_user_ids", ["user-admin"])
    monkeypatch.setattr(settings, "annotation_review_enabled", True)
    monkeypatch.setattr(settings, "environment", "development")
    monkeypatch.setattr(
        "skillgap.api.auth.authenticate_request",
        lambda *_: SimpleNamespace(is_signed_in=True, payload={"sub": "user-ordinary"}),
    )
    with TestClient(app) as client:
        assert client.get("/api/v1/account/session").json() == {
            "user_id": "user-ordinary",
            "is_admin": False,
        }
        assert client.get("/api/v1/annotations/status").status_code == 403
        assert client.get("/api/v1/vocabulary/candidates").status_code == 403
        assert client.get("/api/v1/vocabulary/bulk-preview").status_code == 403
        assert client.post("/api/v1/vocabulary/bulk-decisions", json={}).status_code == 403
        assert client.post(
            "/api/v1/vocabulary/candidates/onet31:any/decisions", json={}
        ).status_code == 403
        assert client.get("/api/v1/vocabulary/cycles").status_code == 403
        assert client.get(f"/api/v1/vocabulary/cycles/{'a' * 24}/audit").status_code == 403
        assert client.post(
            f"/api/v1/vocabulary/cycles/{'a' * 24}/audit/open:any", json={}
        ).status_code == 403


def test_admin_identity_is_server_controlled(monkeypatch) -> None:
    monkeypatch.setattr(settings, "clerk_jwt_key", "synthetic-public-key")
    monkeypatch.setattr(settings, "admin_clerk_user_ids", ["user-admin"])
    monkeypatch.setattr(
        "skillgap.api.auth.authenticate_request",
        lambda *_: SimpleNamespace(is_signed_in=True, payload={"sub": "user-admin"}),
    )
    with TestClient(app) as client:
        assert client.get("/api/v1/account/session").json()["is_admin"] is True


def test_preferences_reject_unrecognised_pathways_and_duplicate_skills(monkeypatch) -> None:
    monkeypatch.setattr(settings, "clerk_jwt_key", "synthetic-public-key")
    monkeypatch.setattr(
        "skillgap.api.auth.authenticate_request",
        lambda *_: SimpleNamespace(is_signed_in=True, payload={"sub": "user-ordinary"}),
    )
    with TestClient(app) as client:
        unknown_role = client.put(
            "/api/v1/account/preferences",
            json={"role_family": "healthcare", "known_skill_ids": []},
        )
        duplicate_skill = client.put(
            "/api/v1/account/preferences",
            json={"role_family": "data_ai", "known_skill_ids": ["python", "python"]},
        )
    assert unknown_role.status_code == 422
    assert duplicate_skill.status_code == 422


def test_preferences_allow_skills_without_a_pathway() -> None:
    profile = PreferenceInput.model_validate({"known_skill_ids": ["python"]})
    assert profile.role_family is None
    assert profile.known_skill_ids == ["python"]
