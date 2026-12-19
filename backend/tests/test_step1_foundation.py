"""Étape 1 : santé de l'API, format JSON unifié, configuration et modèle de données."""
import pytest
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.core.permissions import Permission, Role, has_permission
from app.models import Application, Quota, User


def test_health_returns_unified_success_format(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["data"]["status"] == "ok"
    assert "message" in body


def test_unknown_route_returns_unified_error_format(client):
    r = client.get("/api/v1/does-not-exist")
    assert r.status_code == 404
    body = r.json()
    assert body["success"] is False
    assert body["error"]["code"] == "NOT_FOUND"


def test_settings_refuse_missing_or_weak_secrets(monkeypatch):
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, JWT_SECRET_KEY="trop-court", API_KEY_PEPPER="p" * 40)


def test_rbac_matrix():
    assert has_permission(Role.ADMIN, Permission.QUOTA_UPDATE)
    assert has_permission(Role.ADMIN, Permission.USER_MANAGE)
    for role in (Role.DEVELOPER, Role.CONSUMER):
        assert has_permission(role, Permission.KEY_CREATE_OWN)
        assert not has_permission(role, Permission.QUOTA_UPDATE)
        assert not has_permission(role, Permission.USER_MANAGE)
        assert not has_permission(role, Permission.KEY_REVOKE_ALL)


def test_unique_email_constraint(db_session):
    db_session.add(User(email="a@test.io", full_name="A", password_hash="h"))
    db_session.commit()
    db_session.add(User(email="a@test.io", full_name="B", password_hash="h"))
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_quota_constraints_reject_incoherent_limits(db_session):
    user = User(email="q@test.io", full_name="Q", password_hash="h")
    app_ = Application(name="demo", owner=user)
    db_session.add_all([user, app_])
    db_session.commit()
    # per_minute > per_hour : incohérent
    db_session.add(Quota(application_id=app_.id, per_minute=100, per_hour=10, per_day=1000))
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_root_and_prefix_give_directions_instead_of_404(client):
    for path in ("/", "/api/v1"):
        r = client.get(path)
        assert r.status_code == 200, path
        body = r.json()
        assert body["success"] is True
        assert body["data"]["links"]["health"] == "/api/v1/health"
        assert body["data"]["links"]["docs"] == "/docs"  # hors production
