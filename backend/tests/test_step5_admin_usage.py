"""Étape 5 : supervision (usage, p95, quotas consommés), historique, quotas,
administration (suspension, rôles, déverrouillage, révocations, plans)."""
import logging
from datetime import timedelta

import pytest

from app.core.config import get_settings
from app.core.plans import PLAN_LIMITS
from app.core.timeutils import utcnow
from app.models import Plan, Quota, UsageLog, User
from app.services.usage_service import percentile
from repositories.usage_repository import UsageRepository
from tests.helpers import (
    API, admin_headers, auth_headers, bearer, create_app, create_key, login, register,
)

SENTIMENT = f"{API}/ai/sentiment"


# ======================= Fixtures =======================

@pytest.fixture()
def alice(client):
    # Développeuse : accès aux métriques détaillées et à l'historique
    return auth_headers(client, "alice@demo.io", role="developer")


@pytest.fixture()
def bob(client):
    return auth_headers(client, "bob@demo.io")


@pytest.fixture()
def admin(client, db_session):
    return admin_headers(client, db_session)


@pytest.fixture()
def alice_app(client, alice):
    return create_app(client, alice, name="AliceApp").json()["data"]["id"]


@pytest.fixture()
def alice_key(client, alice, alice_app):
    return create_key(client, alice, alice_app).json()["data"]["api_key"]


def ai_call(client, key, text="super produit"):
    return client.post(SENTIMENT, json={"text": text}, headers={"X-API-Key": key})


def user_id(db_session, email):
    db_session.expire_all()
    return db_session.query(User).filter_by(email=email).one().id


# ======================= Percentile =======================

def test_percentile_nearest_rank():
    assert percentile(list(range(1, 101)), 95) == 95
    assert percentile([10.0], 95) == 10.0
    assert percentile([], 95) is None
    assert percentile([1, 2, 3, 4, 100], 95) == 100


# ======================= /usage =======================

def test_usage_stats_for_owner(client, db_session, alice, alice_app, alice_key):
    q = db_session.query(Quota).filter_by(application_id=alice_app).one()
    q.per_minute = 3
    db_session.commit()
    for _ in range(4):
        ai_call(client, alice_key)  # 3 OK + 1 refus 429

    r = client.get(f"{API}/usage", headers=alice)
    assert r.status_code == 200
    d = r.json()["data"]
    assert d["totals"] == {
        "calls": 4, "success": 3, "refused": 1, "errors": 0, "refusal_rate": 0.25
    }
    assert d["refusals_by_reason"] == {"QUOTA_EXCEEDED": 1}
    assert d["by_status"] == {"200": 3, "429": 1}
    assert d["latency_ms"]["avg"] is not None and d["latency_ms"]["p95"] is not None
    assert d["latency_ms"]["avg_inference"] is not None
    assert d["by_endpoint"][0]["endpoint"] == "/api/v1/ai/sentiment"
    assert sum(b["calls"] for b in d["timeline"]) == 4

    app_stats = d["applications"][0]
    assert app_stats["active_keys"] == 1 and app_stats["calls_in_period"] == 4
    assert app_stats["quota"]["minute"] == {"limit": 3, "used": 3, "ratio": 1.0}


def test_usage_is_isolated_between_owners(client, alice_key, bob):
    ai_call(client, alice_key)
    d = client.get(f"{API}/usage", headers=bob).json()["data"]
    assert d["totals"]["calls"] == 0 and d["applications"] == []


def test_usage_of_other_users_app_is_404(client, alice_app, bob):
    assert client.get(f"{API}/usage?application_id={alice_app}", headers=bob).status_code == 404


def test_usage_scope_all_admin_only(client, alice_key, bob, admin):
    ai_call(client, alice_key)
    assert client.get(f"{API}/usage?scope=all", headers=bob).status_code == 403
    d = client.get(f"{API}/usage?scope=all", headers=admin).json()["data"]
    assert d["totals"]["calls"] >= 1 and len(d["applications"]) == 1


@pytest.mark.parametrize("query", ["period=year", "scope=everything", "application_id=0"])
def test_usage_invalid_params(client, alice, query):
    assert client.get(f"{API}/usage?{query}", headers=alice).status_code == 422


def test_usage_requires_auth(client):
    assert client.get(f"{API}/usage").status_code == 401


# ======================= /usage/logs =======================

def test_logs_pagination_and_ip_privacy(client, alice, alice_key, admin):
    for _ in range(5):
        ai_call(client, alice_key)
    d = client.get(f"{API}/usage/logs?page=1&page_size=2", headers=alice).json()["data"]
    assert d["total"] == 5 and d["pages"] == 3 and len(d["items"]) == 2
    assert d["items"][0]["id"] > d["items"][1]["id"]  # plus récents d'abord
    assert "client_ip" not in d["items"][0]  # donnée personnelle masquée au propriétaire

    page3 = client.get(f"{API}/usage/logs?page=3&page_size=2", headers=alice).json()["data"]
    assert len(page3["items"]) == 1

    admin_items = client.get(f"{API}/usage/logs?scope=all", headers=admin).json()["data"]["items"]
    assert "client_ip" in admin_items[0]


def test_logs_filter_by_status(client, db_session, alice, alice_app, alice_key):
    q = db_session.query(Quota).filter_by(application_id=alice_app).one()
    q.per_minute = 1
    db_session.commit()
    ai_call(client, alice_key)
    ai_call(client, alice_key)
    d = client.get(f"{API}/usage/logs?status_code=429", headers=alice).json()["data"]
    assert d["total"] == 1 and d["items"][0]["error_code"] == "QUOTA_EXCEEDED"


def test_logs_page_size_capped(client, alice):
    assert client.get(f"{API}/usage/logs?page_size=1000", headers=alice).status_code == 422


# ======================= PUT /quotas =======================

def test_admin_updates_quota_effective_immediately(client, db_session, alice_app, alice_key, admin):
    r = client.put(f"{API}/quotas/{alice_app}", headers=admin,
                   json={"per_minute": 1, "per_hour": 10, "per_day": 100})
    assert r.status_code == 200 and r.json()["data"]["quota"]["per_minute"] == 1
    assert ai_call(client, alice_key).status_code == 200
    assert ai_call(client, alice_key).status_code == 429


def test_non_admin_cannot_update_quota(client, alice, alice_app):
    r = client.put(f"{API}/quotas/{alice_app}", headers=alice,
                   json={"per_minute": 1000, "per_hour": 10000, "per_day": 100000})
    assert r.status_code == 403


@pytest.mark.parametrize(
    "body",
    [
        {"per_minute": 100, "per_hour": 10, "per_day": 1000},  # incohérent
        {"per_minute": 0, "per_hour": 10, "per_day": 100},
        {"per_minute": 1, "per_hour": 10},
        {"per_minute": 1, "per_hour": 10, "per_day": 100, "extra": True},
    ],
)
def test_quota_validation(client, alice_app, admin, body):
    assert client.put(f"{API}/quotas/{alice_app}", headers=admin, json=body).status_code == 422


def test_quota_unknown_app(client, admin):
    r = client.put(f"{API}/quotas/999", headers=admin,
                   json={"per_minute": 1, "per_hour": 1, "per_day": 1})
    assert r.status_code == 404


# ======================= Accès vertical (non-admin) =======================

@pytest.mark.parametrize(
    "method, path, body",
    [
        ("get", "/admin/stats", None),
        ("get", "/admin/users", None),
        ("get", "/admin/permissions", None),
        ("patch", "/admin/users/1/status", {"is_active": False}),
        ("patch", "/admin/users/1/role", {"role": "admin"}),
        ("post", "/admin/users/1/unlock", None),
        ("post", "/admin/users/1/revoke-sessions", None),
        ("patch", "/admin/apps/1/status", {"is_active": False}),
        ("patch", "/admin/apps/1/plan", {"plan": "enterprise"}),
        ("post", "/admin/apps/1/revoke-keys", None),
        ("put", "/quotas/1", {"per_minute": 999, "per_hour": 9999, "per_day": 99999}),
    ],
)
@pytest.mark.parametrize("role", ["consumer", "developer"])
def test_admin_routes_forbidden_for_non_admin(client, method, path, body, role):
    """Escalade verticale : un corps VALIDE est envoyé, seul le rôle doit bloquer."""
    headers = auth_headers(client, f"{role}@demo.io", role=role)
    kwargs = {"json": body} if body is not None else {}
    r = getattr(client, method)(f"{API}{path}", headers=headers, **kwargs)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "FORBIDDEN"


def test_self_promotion_impossible(client, db_session, alice):
    uid = user_id(db_session, "alice@demo.io")
    r = client.patch(f"{API}/admin/users/{uid}/role", headers=alice, json={"role": "admin"})
    assert r.status_code == 403


# ======================= Suspension de compte =======================

def test_suspend_user_cuts_everything_immediately(client, db_session, alice, alice_key, admin):
    tokens = login(client, email="alice@demo.io").json()["data"]
    uid = user_id(db_session, "alice@demo.io")

    r = client.patch(f"{API}/admin/users/{uid}/status", headers=admin,
                     json={"is_active": False, "reason": "Activité suspecte"})
    assert r.status_code == 200 and r.json()["data"]["is_active"] is False

    assert client.get(f"{API}/auth/me", headers=alice).status_code == 401  # JWT révoqué
    assert ai_call(client, alice_key).status_code == 403  # clés API coupées
    assert client.post(f"{API}/auth/refresh",
                       json={"refresh_token": tokens["refresh_token"]}).status_code == 401
    assert login(client, email="alice@demo.io").status_code == 403

    # Réactivation
    client.patch(f"{API}/admin/users/{uid}/status", headers=admin, json={"is_active": True})
    assert login(client, email="alice@demo.io").status_code == 200
    assert ai_call(client, alice_key).status_code == 200


def test_admin_cannot_suspend_self(client, db_session, admin):
    uid = user_id(db_session, "admin@demo.io")
    r = client.patch(f"{API}/admin/users/{uid}/status", headers=admin, json={"is_active": False})
    assert r.status_code == 409 and r.json()["error"]["code"] == "CANNOT_MODIFY_SELF"


def test_suspend_unknown_user(client, admin):
    r = client.patch(f"{API}/admin/users/999/status", headers=admin, json={"is_active": False})
    assert r.status_code == 404


# ======================= Rôles =======================

def test_role_change_revokes_old_token_and_applies(client, db_session, admin):
    old = auth_headers(client, "carol@demo.io")
    uid = user_id(db_session, "carol@demo.io")
    r = client.patch(f"{API}/admin/users/{uid}/role", headers=admin, json={"role": "admin"})
    assert r.status_code == 200 and r.json()["data"]["role"] == "admin"

    assert client.get(f"{API}/auth/me", headers=old).status_code == 401
    new = bearer(login(client, email="carol@demo.io").json()["data"]["access_token"])
    assert client.get(f"{API}/admin/stats", headers=new).status_code == 200


def test_list_users_with_filters(client, admin):
    register(client, "dev1@demo.io", role="developer")
    register(client, "cons1@demo.io")
    d = client.get(f"{API}/admin/users?role=developer", headers=admin).json()["data"]
    assert [u["email"] for u in d["items"]] == ["dev1@demo.io"]
    d = client.get(f"{API}/admin/users?search=CONS", headers=admin).json()["data"]
    assert d["total"] == 1
    assert "password_hash" not in str(d)


# ======================= Réinitialisation & révocation des accès =======================

def test_admin_unlocks_locked_account(client, db_session, admin):
    register(client, "dave@demo.io")
    for _ in range(get_settings().MAX_LOGIN_ATTEMPTS):
        login(client, email="dave@demo.io", password="WrongPassw0rd")
    assert login(client, email="dave@demo.io").status_code == 429

    uid = user_id(db_session, "dave@demo.io")
    r = client.post(f"{API}/admin/users/{uid}/unlock", headers=admin)
    assert r.status_code == 200 and r.json()["data"]["locked_until"] is None
    assert login(client, email="dave@demo.io").status_code == 200


def test_revoke_sessions_is_immediate(client, db_session, admin):
    register(client, "eve@demo.io")
    tokens = login(client, email="eve@demo.io").json()["data"]
    uid = user_id(db_session, "eve@demo.io")
    assert client.post(f"{API}/admin/users/{uid}/revoke-sessions", headers=admin).status_code == 200

    r = client.get(f"{API}/auth/me", headers=bearer(tokens["access_token"]))
    assert r.status_code == 401 and r.json()["error"]["code"] == "TOKEN_REVOKED"
    assert client.post(f"{API}/auth/refresh",
                       json={"refresh_token": tokens["refresh_token"]}).status_code == 401
    assert login(client, email="eve@demo.io").status_code == 200  # peut se reconnecter


# ======================= Applications =======================

def test_suspend_application(client, alice, alice_app, alice_key, admin):
    r = client.patch(f"{API}/admin/apps/{alice_app}/status", headers=admin,
                     json={"is_active": False})
    assert r.status_code == 200
    assert ai_call(client, alice_key).json()["error"]["code"] == "APPLICATION_DISABLED"
    assert create_key(client, alice, alice_app).status_code == 403

    client.patch(f"{API}/admin/apps/{alice_app}/status", headers=admin, json={"is_active": True})
    assert ai_call(client, alice_key).status_code == 200


def test_change_plan_applies_plan_quota(client, alice_app, admin):
    r = client.patch(f"{API}/admin/apps/{alice_app}/plan", headers=admin, json={"plan": "pro"})
    pro = PLAN_LIMITS[Plan.PRO]
    q = r.json()["data"]["quota"]
    assert r.json()["data"]["plan"] == "pro"
    assert (q["per_minute"], q["per_hour"], q["per_day"]) == (pro.per_minute, pro.per_hour, pro.per_day)


def test_change_plan_can_keep_custom_quota(client, alice_app, admin):
    client.put(f"{API}/quotas/{alice_app}", headers=admin,
               json={"per_minute": 7, "per_hour": 70, "per_day": 700})
    r = client.patch(f"{API}/admin/apps/{alice_app}/plan", headers=admin,
                     json={"plan": "enterprise", "apply_default_quota": False})
    assert r.json()["data"]["quota"]["per_minute"] == 7


def test_revoke_all_app_keys(client, alice, alice_app, alice_key, admin):
    create_key(client, alice, alice_app, name="k2")
    r = client.post(f"{API}/admin/apps/{alice_app}/revoke-keys", headers=admin)
    assert r.json()["data"]["revoked"] == 2
    assert ai_call(client, alice_key).json()["error"]["code"] == "API_KEY_REVOKED"


# ======================= Vue d'ensemble & audit =======================

def test_admin_stats_overview(client, alice, alice_app, alice_key, admin):
    ai_call(client, alice_key)
    d = client.get(f"{API}/admin/stats", headers=admin).json()["data"]
    assert d["users"]["total"] == 2 and d["users"]["by_role"] == {"admin": 1, "developer": 1}
    assert d["applications"]["by_plan"] == {"free": 1}
    assert d["api_keys"]["active"] == 1
    assert d["usage_24h"]["totals"]["calls"] >= 1


def test_permission_matrix(client, admin):
    d = client.get(f"{API}/admin/permissions", headers=admin).json()["data"]
    assert "quota:update" in d["admin"] and "quota:update" not in d["consumer"]


def test_admin_actions_are_audited(client, db_session, alice, admin, caplog):
    caplog.set_level(logging.INFO, logger="apisec.audit")
    uid = user_id(db_session, "alice@demo.io")
    client.patch(f"{API}/admin/users/{uid}/status", headers=admin,
                 json={"is_active": False, "reason": "test"})
    assert f"action=suspend_user target_user_id={uid}" in caplog.text


# ======================= Conservation des données =======================

def test_usage_log_retention_purge(db_session):
    db_session.add_all([
        UsageLog(request_id="old", method="GET", endpoint="/x", status_code=200, duration_ms=1,
                 timestamp=utcnow() - timedelta(days=100)),
        UsageLog(request_id="new", method="GET", endpoint="/x", status_code=200, duration_ms=1),
    ])
    db_session.commit()
    assert UsageRepository(db_session).purge_before(utcnow() - timedelta(days=90)) == 1
    assert [entry.request_id for entry in db_session.query(UsageLog)] == ["new"]
