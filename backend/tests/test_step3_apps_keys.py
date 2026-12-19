"""Étape 3 : applications, clés API (affichage unique, hash, révocation), accès horizontal."""
import logging
from datetime import timedelta

import pytest

from app.core.plans import MAX_ACTIVE_KEYS_PER_APP, PLAN_LIMITS
from app.core.responses import AppError
from app.core.timeutils import utcnow
from app.models import ApiKey, Application, Plan, User
from app.services.api_key_service import ApiKeyService
from tests.helpers import API, admin_headers, auth_headers, create_app, create_key


@pytest.fixture()
def alice(client):
    return auth_headers(client, "alice@demo.io")


@pytest.fixture()
def bob(client):
    return auth_headers(client, "bob@demo.io")


@pytest.fixture()
def alice_app(client, alice):
    return create_app(client, alice).json()["data"]


# ---------------- Applications ----------------

def test_create_app_with_default_free_quota(client, alice):
    r = create_app(client, alice, description="Démo")
    assert r.status_code == 201
    data = r.json()["data"]
    free = PLAN_LIMITS[Plan.FREE]
    assert data["plan"] == "free" and data["is_active"] is True
    assert data["quota"] == {
        "per_minute": free.per_minute, "per_hour": free.per_hour, "per_day": free.per_day
    }
    assert data["active_keys"] == 0


def test_create_app_requires_auth(client):
    assert create_app(client, {}).status_code == 401


def test_user_cannot_choose_plan(client, alice):
    r = create_app(client, alice, plan="enterprise")
    assert r.status_code == 422


@pytest.mark.parametrize("name", ["ab", "<script>", "x" * 101, "   "])
def test_create_app_invalid_name(client, alice, name):
    assert create_app(client, alice, name=name).status_code == 422


def test_duplicate_app_name_per_owner(client, alice, bob):
    assert create_app(client, alice, name="Shop").status_code == 201
    r = create_app(client, alice, name="shop")
    assert r.status_code == 409 and r.json()["error"]["code"] == "APP_NAME_EXISTS"
    assert create_app(client, bob, name="Shop").status_code == 201  # autre propriétaire : OK


def test_list_only_own_apps(client, alice, bob):
    create_app(client, alice, name="AppA")
    create_app(client, bob, name="AppB")
    names = [a["name"] for a in client.get(f"{API}/apps", headers=alice).json()["data"]]
    assert names == ["AppA"]


def test_horizontal_access_to_other_app_returns_404(client, alice_app, bob):
    r = client.get(f"{API}/apps/{alice_app['id']}", headers=bob)
    assert r.status_code == 404


def test_scope_all_admin_only(client, db_session, alice_app, bob):
    assert client.get(f"{API}/apps?scope=all", headers=bob).status_code == 403
    admin = admin_headers(client, db_session)
    r = client.get(f"{API}/apps?scope=all", headers=admin)
    assert r.status_code == 200 and len(r.json()["data"]) == 1
    assert client.get(f"{API}/apps/{alice_app['id']}", headers=admin).status_code == 200


# ---------------- Clés API : création ----------------

def test_key_shown_once_and_stored_hashed(client, db_session, alice, alice_app):
    r = create_key(client, alice, alice_app["id"])
    assert r.status_code == 201
    assert r.headers["Cache-Control"] == "no-store"
    data = r.json()["data"]
    raw = data["api_key"]
    assert raw.startswith(data["key"]["prefix"] + "_")
    assert "warning" in data

    stored = db_session.query(ApiKey).one()
    assert stored.key_hash != raw and raw not in stored.key_hash
    assert len(stored.key_hash) == 64

    # Plus jamais réaffichée : ni dans la liste, ni la clé, ni son hash
    listing = client.get(f"{API}/keys", headers=alice)
    assert listing.status_code == 200
    assert raw not in listing.text and stored.key_hash not in listing.text
    assert listing.json()["data"][0]["prefix"] == data["key"]["prefix"]


def test_keys_are_unique_and_random(client, alice, alice_app):
    raws = {create_key(client, alice, alice_app["id"], name=f"k{i}").json()["data"]["api_key"]
            for i in range(3)}
    assert len(raws) == 3


def test_key_with_expiration(client, alice, alice_app):
    data = create_key(client, alice, alice_app["id"], expires_in_days=30).json()["data"]["key"]
    assert data["expires_at"] is not None


@pytest.mark.parametrize("days", [0, -1, 366])
def test_key_invalid_expiration(client, alice, alice_app, days):
    assert create_key(client, alice, alice_app["id"], expires_in_days=days).status_code == 422


def test_cannot_create_key_for_other_users_app(client, alice_app, bob):
    assert create_key(client, bob, alice_app["id"]).status_code == 404


def test_active_key_limit(client, alice, alice_app):
    for i in range(MAX_ACTIVE_KEYS_PER_APP):
        assert create_key(client, alice, alice_app["id"], name=f"k{i}").status_code == 201
    r = create_key(client, alice, alice_app["id"], name="extra")
    assert r.status_code == 409 and r.json()["error"]["code"] == "KEY_LIMIT_REACHED"


def test_list_keys_of_other_users_app_returns_404(client, alice_app, bob):
    r = client.get(f"{API}/keys?application_id={alice_app['id']}", headers=bob)
    assert r.status_code == 404


# ---------------- Clés API : révocation ----------------

def test_revoke_own_key(client, alice, alice_app):
    key_id = create_key(client, alice, alice_app["id"]).json()["data"]["key"]["id"]
    assert client.delete(f"{API}/keys/{key_id}", headers=alice).status_code == 204
    k = client.get(f"{API}/keys", headers=alice).json()["data"][0]
    assert k["status"] == "revoked" and k["revoked_at"] is not None
    # idempotent
    assert client.delete(f"{API}/keys/{key_id}", headers=alice).status_code == 204


def test_revoke_other_users_key_returns_404(client, alice, alice_app, bob):
    key_id = create_key(client, alice, alice_app["id"]).json()["data"]["key"]["id"]
    assert client.delete(f"{API}/keys/{key_id}", headers=bob).status_code == 404


def test_admin_can_revoke_any_key(client, db_session, alice, alice_app):
    key_id = create_key(client, alice, alice_app["id"]).json()["data"]["key"]["id"]
    admin = admin_headers(client, db_session)
    assert client.delete(f"{API}/keys/{key_id}", headers=admin).status_code == 204


def test_revoke_unknown_key_404(client, alice):
    assert client.delete(f"{API}/keys/9999", headers=alice).status_code == 404


# ---------------- Authentification par clé (utilisée par la passerelle) ----------------

def _new_key(client, alice, alice_app, **extra):
    return create_key(client, alice, alice_app["id"], **extra).json()["data"]


def _auth_error(db_session, raw) -> AppError:
    with pytest.raises(AppError) as exc:
        ApiKeyService(db_session).authenticate(raw)
    return exc.value


def test_authenticate_valid_key(client, db_session, alice, alice_app):
    raw = _new_key(client, alice, alice_app)["api_key"]
    key = ApiKeyService(db_session).authenticate(raw)
    assert key.application_id == alice_app["id"]
    assert key.last_used_at is not None


@pytest.mark.parametrize("raw", [None, "", "abc", "sk_zzzzzzzz_" + "a" * 43])
def test_authenticate_missing_or_malformed_key(db_session, raw):
    assert _auth_error(db_session, raw).status_code == 401


def test_authenticate_correct_prefix_wrong_secret(client, db_session, alice, alice_app):
    raw = _new_key(client, alice, alice_app)["api_key"]
    forged = raw[:12] + ("A" if raw[12] != "A" else "B") + raw[13:]
    assert _auth_error(db_session, forged).code == "INVALID_API_KEY"


def test_authenticate_revoked_key(client, db_session, alice, alice_app):
    data = _new_key(client, alice, alice_app)
    client.delete(f"{API}/keys/{data['key']['id']}", headers=alice)
    assert _auth_error(db_session, data["api_key"]).code == "API_KEY_REVOKED"


def test_authenticate_expired_key(client, db_session, alice, alice_app):
    data = _new_key(client, alice, alice_app, expires_in_days=1)
    key = db_session.get(ApiKey, data["key"]["id"])
    key.expires_at = utcnow() - timedelta(seconds=1)
    db_session.commit()
    assert _auth_error(db_session, data["api_key"]).code == "API_KEY_EXPIRED"


def test_authenticate_suspended_app_or_owner(client, db_session, alice, alice_app):
    raw = _new_key(client, alice, alice_app)["api_key"]
    app = db_session.get(Application, alice_app["id"])
    app.is_active = False
    db_session.commit()
    assert _auth_error(db_session, raw).code == "APPLICATION_DISABLED"

    app.is_active = True
    db_session.query(User).filter_by(email="alice@demo.io").one().is_active = False
    db_session.commit()
    assert _auth_error(db_session, raw).code == "ACCOUNT_DISABLED"


def test_no_key_in_logs(client, alice, alice_app, caplog):
    caplog.set_level(logging.DEBUG)
    data = _new_key(client, alice, alice_app)
    client.delete(f"{API}/keys/{data['key']['id']}", headers=alice)
    assert data["api_key"] not in caplog.text
    assert data["key"]["prefix"] in caplog.text  # le préfixe, lui, est tracé
