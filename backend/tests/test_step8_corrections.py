"""Étape 8 : tests de non-régression des corrections d'avant soutenance (un test par bug)."""
import threading
from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.api.v1 import ai as ai_module
from app.core.config import Settings
from app.core.rate_limiter import FixedWindowRateLimiter, quota_limiter
from app.core.timeutils import utcnow
from app.models import ApiKey, UsageLog, User
from app.services import bootstrap
from tests.helpers import (
    API, PWD, admin_headers, auth_headers, bearer, create_app, create_key, login, register,
)

SENTIMENT = f"{API}/ai/sentiment"


@pytest.fixture()
def alice(client):
    return auth_headers(client, "alice@demo.io", role="developer")


@pytest.fixture()
def alice_app(client, alice):
    return create_app(client, alice).json()["data"]


@pytest.fixture()
def admin(client, db_session):
    return admin_headers(client, db_session)


def _key(client, headers, app_id, **extra):
    return create_key(client, headers, app_id, **extra).json()["data"]


# ---------------- 1. Clé expirée ----------------

def test_expired_keys_do_not_count_as_active(client, db_session, alice, alice_app):
    for i in range(5):
        _key(client, alice, alice_app["id"], name=f"k{i}", expires_in_days=1)
    assert create_key(client, alice, alice_app["id"], name="k5").status_code == 409
    for k in db_session.query(ApiKey).all():
        k.expires_at = utcnow() - timedelta(minutes=1)
    db_session.commit()
    assert create_key(client, alice, alice_app["id"], name="k6").status_code == 201
    app = client.get(f"{API}/apps/{alice_app['id']}", headers=alice).json()["data"]
    assert app["active_keys"] == 1


# ---------------- 2 et 11. Entrées mal formées ----------------

@pytest.mark.parametrize("url", [
    "/apps/1000000000000000000000000000000",
    "/usage/logs?page=1000000000000000000000000000000",
    "/usage?application_id=1000000000000000000000000000000",
])
def test_huge_integer_is_422_not_500(client, alice, url):
    r = client.get(f"{API}{url}", headers=alice)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_malformed_json_is_400(client, alice):
    r = client.post(f"{API}/apps", content=b'{"name": "abc"', headers={
        **alice, "Content-Type": "application/json"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "BAD_REQUEST"


# ---------------- 3 et 4. Noms d'application ----------------

def test_concurrent_duplicate_app_name_is_409(client, alice, monkeypatch):
    from repositories.application_repository import ApplicationRepository
    create_app(client, alice, name="Doublon")
    monkeypatch.setattr(ApplicationRepository, "name_exists", lambda *a: False)  # course simulée
    r = create_app(client, alice, name="Doublon")
    assert r.status_code == 409 and r.json()["error"]["code"] == "APP_NAME_EXISTS"


def test_duplicate_name_with_accents_is_refused(client, alice):
    assert create_app(client, alice, name="Été app").status_code == 201
    assert create_app(client, alice, name="été APP").status_code == 409


# ---------------- 5. Nom de clé vide ----------------

def test_blank_key_name_is_refused(client, alice, alice_app):
    r = create_key(client, alice, alice_app["id"], name="   ")
    assert r.status_code == 422


# ---------------- 6. Dates en UTC ----------------

def test_dates_always_have_utc_offset(client, alice, alice_app):
    listed = client.get(f"{API}/apps", headers=alice).json()["data"][0]
    assert listed["created_at"].endswith(("Z", "+00:00"))
    me = client.get(f"{API}/auth/me", headers=alice).json()["data"]
    assert me["created_at"].endswith(("Z", "+00:00"))


# ---------------- 7 et 8. Statistiques ----------------

def test_5xx_are_errors_not_refusals_in_timeline(client, alice, alice_app, fake_analyzer):
    raw = _key(client, alice, alice_app["id"])["api_key"]
    client.post(SENTIMENT, json={"text": "super"}, headers={"X-API-Key": raw})
    fake_analyzer.fail = True
    assert client.post(SENTIMENT, json={"text": "super"},
                       headers={"X-API-Key": raw}).status_code == 503
    d = client.get(f"{API}/usage", params={"period": "hour"}, headers=alice).json()["data"]
    assert sum(b["errors"] for b in d["timeline"]) == 1
    assert sum(b["refused"] for b in d["timeline"]) == 0


def test_health_is_not_logged(client, db_session):
    before = db_session.query(UsageLog).count()
    for _ in range(5):
        assert client.get(f"{API}/health").status_code == 200
    assert db_session.query(UsageLog).count() == before


# ---------------- 9 et 10. Administration ----------------

def test_lock_shown_only_while_active(client, db_session, admin):
    register(client, email="bob@demo.io")
    bob = db_session.query(User).filter_by(email="bob@demo.io").one()
    bob.locked_until = utcnow() - timedelta(minutes=1)  # verrou terminé
    db_session.commit()
    items = client.get(f"{API}/admin/users", params={"search": "bob"}, headers=admin).json()
    assert items["data"]["items"][0]["locked_until"] is None


def test_user_search_escapes_sql_wildcards(client, admin):
    register(client, email="bob@demo.io")
    for term in ("%", "_"):
        r = client.get(f"{API}/admin/users", params={"search": term}, headers=admin).json()
        assert r["data"]["total"] == 0


# ---------------- 12. Markdown dans le nom ----------------

@pytest.mark.parametrize("name", ["![x](http://evil.test/p.png)", "[clic](http://evil.test)", "<b>x</b>"])
def test_markdown_in_full_name_is_refused(client, name):
    r = client.post(f"{API}/auth/register", json={
        "email": "eve@demo.io", "full_name": name, "password": PWD})
    assert r.status_code == 422


def test_normal_names_are_accepted(client):
    for i, name in enumerate(["Hiba Berni", "Zineb Azoulay", "Jean-Pierre O'Neil", "Élodie M."]):
        r = client.post(f"{API}/auth/register", json={
            "email": f"u{i}@demo.io", "full_name": name, "password": PWD})
        assert r.status_code == 201, name


# ---------------- 13. Refresh token rejoué ----------------

def test_refresh_reuse_also_invalidates_access_tokens(client):
    register(client)
    tokens = login(client).json()["data"]
    assert client.post(f"{API}/auth/refresh",
                       json={"refresh_token": tokens["refresh_token"]}).status_code == 200
    replay = client.post(f"{API}/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert replay.status_code == 401
    assert client.get(f"{API}/auth/me", headers=bearer(tokens["access_token"])).status_code == 401


# ---------------- 44. Deux renouvellements simultanés ----------------

def test_refresh_token_is_consumed_atomically(client, db_session):
    from repositories.refresh_token_repository import RefreshTokenRepository
    register(client)
    login(client)
    from app.models import RefreshToken
    stored = db_session.query(RefreshToken).one()
    repo = RefreshTokenRepository(db_session)
    assert repo.consume(stored.id) is True
    assert repo.consume(stored.id) is False  # le second « gagnant » est refusé


# ---------------- 15. Utilisateur dans le journal ----------------

def test_login_and_register_are_logged_with_user(client, db_session):
    register(client)
    login(client)
    rows = db_session.query(UsageLog).filter(UsageLog.endpoint.like("%/auth/%")).all()
    assert len(rows) == 2 and all(r.user_id is not None for r in rows)


# ---------------- 16. Limite d'appels IA simultanés ----------------

def test_ai_busy_returns_503(client, alice, alice_app, monkeypatch):
    raw = _key(client, alice, alice_app["id"])["api_key"]
    monkeypatch.setattr(ai_module, "_slots", threading.BoundedSemaphore(1))
    ai_module._slots.acquire()  # le seul créneau est occupé
    r = client.post(SENTIMENT, json={"text": "super"}, headers={"X-API-Key": raw})
    assert r.status_code == 503 and r.json()["error"]["code"] == "AI_SERVICE_BUSY"
    assert r.headers["Retry-After"] == "2"


# ---------------- 32. Quota rendu sur 503 ----------------

def test_quota_is_refunded_when_ai_fails(client, alice, alice_app, fake_analyzer):
    raw = _key(client, alice, alice_app["id"])["api_key"]
    fake_analyzer.fail = True
    for _ in range(3):
        client.post(SENTIMENT, json={"text": "super"}, headers={"X-API-Key": raw})
    used = quota_limiter.usage(f"app:{alice_app['id']}", ["minute", "hour", "day"])
    assert used == {"minute": 0, "hour": 0, "day": 0}


def test_limiter_refund_never_goes_negative():
    lim = FixedWindowRateLimiter(clock=lambda: 1000.0)
    res = lim.hit("k", {"minute": 5})
    lim.refund(res)
    lim.refund(res)
    assert lim.usage("k", ["minute"]) == {"minute": 0}


# ---------------- 17. Corps « chunked » ----------------

def test_chunked_body_without_length_is_411(client, alice):
    def gen():
        yield b'{"name": "abc"}'
    r = client.post(f"{API}/apps", content=gen(), headers={
        **alice, "Content-Type": "application/json"})
    assert r.status_code == 411 and r.json()["error"]["code"] == "LENGTH_REQUIRED"


# ---------------- 18 et 19. Configuration ----------------

_BASE = {"JWT_SECRET_KEY": "j" * 40, "API_KEY_PEPPER": "p" * 40}


def test_unknown_environment_is_refused():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ENVIRONMENT="prod", **_BASE)


@pytest.mark.parametrize("pwd", ["123", "toutenminuscule1", "SANSCHIFFRE", "Court1a"])
def test_weak_admin_password_is_refused(pwd):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ADMIN_EMAIL="a@b.io", ADMIN_PASSWORD=pwd, **_BASE)


def test_strong_admin_password_is_accepted():
    Settings(_env_file=None, ADMIN_EMAIL="a@b.io", ADMIN_PASSWORD="Str0ngPassw0rd", **_BASE)


# ---------------- 23. Messages en français ----------------

def test_validation_messages_are_in_french(client):
    r = client.post(f"{API}/auth/register", json={
        "email": "pas-un-email", "full_name": "Test User", "password": "abc"})
    issues = {d["field"]: d["issue"] for d in r.json()["error"]["details"]}
    assert issues["email"] == "Adresse e-mail invalide"
    assert issues["password"] == "Au moins 10 caractère(s)"


# ---------------- 43. Compte admin initial ----------------

def test_bootstrap_refuses_non_admin_account(db_session, monkeypatch):
    db_session.add(User(email="boss@demo.io", full_name="Pas Admin", password_hash="x"))
    db_session.commit()
    fake = Settings(_env_file=None, ADMIN_EMAIL="boss@demo.io", ADMIN_PASSWORD=PWD, **_BASE)
    monkeypatch.setattr(bootstrap, "get_settings", lambda: fake)
    with pytest.raises(RuntimeError, match="non administrateur"):
        bootstrap.ensure_admin(db_session)


# ---------------- 45. Purge des journaux ----------------

def test_purge_old_logs_removes_only_expired(client, db_session):
    from app.main import purge_old_logs
    old = UsageLog(request_id="old", method="GET", endpoint="/x", status_code=200,
                   duration_ms=1.0, timestamp=utcnow() - timedelta(days=400))
    db_session.add(old)
    db_session.commit()
    total = db_session.query(UsageLog).count()
    assert purge_old_logs() == 1
    db_session.expire_all()
    assert db_session.query(UsageLog).count() == total - 1


# ---------------- STRIDE : injection SQL (requêtes paramétrées par SQLAlchemy) ----------------

def test_sql_injection_attempts_are_inert(client, db_session, admin, alice):
    users_before = db_session.query(User).count()
    # Champ e-mail : refusé par la validation
    r = client.post(f"{API}/auth/login", json={"email": "' OR 1=1 --", "password": "x"})
    assert r.status_code == 422
    # Mot de passe : traité comme une simple chaîne
    r = client.post(f"{API}/auth/login", json={"email": "alice@demo.io", "password": "' OR '1'='1"})
    assert r.status_code == 401
    # Recherche admin : la charge est cherchée telle quelle, aucun compte trouvé
    r = client.get(f"{API}/admin/users", params={"search": "' OR '1'='1"}, headers=admin)
    assert r.status_code == 200 and r.json()["data"]["total"] == 0
    # Nom d'application : refusé par le motif autorisé
    r = create_app(client, alice, name="x'; DROP TABLE users; --")
    assert r.status_code == 422
    db_session.expire_all()
    assert db_session.query(User).count() == users_before  # table intacte


# ---------------- 29 et 30. Blocage par e-mail + IP, IP réelle transmise par le portail ----------------

PORTAL_SECRET = "portal-secret-" + "z" * 40


@pytest.fixture()
def portal_secret(monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "PORTAL_PROXY_SECRET", PORTAL_SECRET)
    return PORTAL_SECRET


def _login_from(client, ip, email="alice@demo.io", password=PWD, secret=PORTAL_SECRET):
    return client.post(f"{API}/auth/login", json={"email": email, "password": password},
                       headers={"X-Portal-Secret": secret, "X-Forwarded-For": ip})


def test_lockout_targets_the_attacker_ip_not_the_account(client, portal_secret):
    from app.core.config import get_settings
    register(client)
    for _ in range(get_settings().MAX_LOGIN_ATTEMPTS):
        assert _login_from(client, "203.0.113.9", password="WrongPassw0rd").status_code == 401
    assert _login_from(client, "203.0.113.9").status_code == 429  # l'attaquant est bloqué
    assert _login_from(client, "198.51.100.7").status_code == 200  # le propriétaire, non


def test_unknown_email_is_locked_like_a_real_one(client, portal_secret):
    from app.core.config import get_settings
    register(client)
    codes = {}
    for email in ("alice@demo.io", "inconnu@demo.io"):
        for _ in range(get_settings().MAX_LOGIN_ATTEMPTS):
            _login_from(client, "203.0.113.9", email=email, password="WrongPassw0rd")
        codes[email] = _login_from(client, "203.0.113.9", email=email).status_code
    assert codes == {"alice@demo.io": 429, "inconnu@demo.io": 429}  # rien n'est révélé


def test_admin_shows_lock_and_unlock_clears_every_ip(client, db_session, admin, portal_secret):
    from app.core.config import get_settings
    register(client)
    for _ in range(get_settings().MAX_LOGIN_ATTEMPTS):
        _login_from(client, "203.0.113.9", password="WrongPassw0rd")
    item = client.get(f"{API}/admin/users", params={"search": "alice"}, headers=admin).json()
    item = item["data"]["items"][0]
    assert item["locked_until"] is not None
    assert client.post(f"{API}/admin/users/{item['id']}/unlock", headers=admin).status_code == 200
    assert _login_from(client, "203.0.113.9").status_code == 200


def test_forwarded_ip_is_used_for_logs_and_ip_limit(client, db_session, portal_secret):
    register(client)
    _login_from(client, "198.51.100.7")
    row = db_session.query(UsageLog).filter(UsageLog.endpoint.like("%/auth/login")).one()
    assert row.client_ip == "198.51.100.7"


@pytest.mark.parametrize("secret", ["mauvais-secret", ""])
def test_forwarded_ip_ignored_without_the_portal_secret(client, db_session, portal_secret, secret):
    register(client)
    client.post(f"{API}/auth/login", json={"email": "alice@demo.io", "password": PWD},
                headers={"X-Portal-Secret": secret, "X-Forwarded-For": "198.51.100.7"})
    row = db_session.query(UsageLog).filter(UsageLog.endpoint.like("%/auth/login")).one()
    assert row.client_ip == "testclient"  # IP de la connexion : en-tête refusé


def test_forwarded_ip_ignored_when_feature_disabled(client, db_session):
    register(client)
    _login_from(client, "198.51.100.7")
    row = db_session.query(UsageLog).filter(UsageLog.endpoint.like("%/auth/login")).one()
    assert row.client_ip == "testclient"


def test_invalid_forwarded_ip_falls_back_to_peer(client, db_session, portal_secret):
    register(client)
    _login_from(client, "pas-une-ip")
    row = db_session.query(UsageLog).filter(UsageLog.endpoint.like("%/auth/login")).one()
    assert row.client_ip == "testclient"


# ---------------- 28. Changer et réinitialiser le mot de passe ----------------

NEW_PWD = "N0uveauPassw0rd"


def test_change_password_revokes_every_session(client):
    register(client)
    t1 = login(client).json()["data"]
    t2 = login(client).json()["data"]  # deuxième session (autre appareil)
    r = client.put(f"{API}/auth/password", headers=bearer(t1["access_token"]),
                   json={"current_password": PWD, "new_password": NEW_PWD})
    assert r.status_code == 200
    for t in (t1, t2):
        assert client.get(f"{API}/auth/me", headers=bearer(t["access_token"])).status_code == 401
        assert client.post(f"{API}/auth/refresh",
                           json={"refresh_token": t["refresh_token"]}).status_code == 401
    assert login(client).status_code == 401
    assert login(client, password=NEW_PWD).status_code == 200


@pytest.mark.parametrize("body,status", [
    ({"current_password": "Mauvais1234", "new_password": NEW_PWD}, 401),
    ({"current_password": PWD, "new_password": "faible"}, 422),
    ({"current_password": PWD, "new_password": "toutenminuscule1"}, 422),
    ({"current_password": PWD, "new_password": PWD}, 422),
])
def test_change_password_rejections(client, alice, body, status):
    r = client.put(f"{API}/auth/password", headers=alice, json=body)
    assert r.status_code == status
    assert login(client, email="alice@demo.io").status_code == 200  # inchangé


def test_change_password_requires_login(client):
    r = client.put(f"{API}/auth/password", json={"current_password": PWD, "new_password": NEW_PWD})
    assert r.status_code == 401


def test_admin_reset_password_shown_once_and_sessions_revoked(client, db_session, admin):
    register(client)
    old = login(client).json()["data"]
    uid = db_session.query(User).filter_by(email="alice@demo.io").one().id
    r = client.post(f"{API}/admin/users/{uid}/reset-password", headers=admin,
                    json={"reason": "mot de passe oublié"})
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
    temporary = r.json()["data"]["temporary_password"]
    assert len(temporary) >= 10
    assert client.get(f"{API}/auth/me", headers=bearer(old["access_token"])).status_code == 401
    assert login(client).status_code == 401
    assert login(client, password=temporary).status_code == 200
    # Le mot de passe temporaire n'est ni en base en clair, ni dans le journal d'audit
    from app.models import AuditLog
    assert temporary not in db_session.get(User, uid).password_hash
    assert all(temporary not in (a.details or "") + (a.reason or "")
               for a in db_session.query(AuditLog).all())


def test_admin_reset_password_permissions(client, db_session, admin, alice):
    uid = db_session.query(User).filter_by(email="alice@demo.io").one().id
    assert client.post(f"{API}/admin/users/{uid}/reset-password", headers=alice).status_code == 403
    me = client.get(f"{API}/auth/me", headers=admin).json()["data"]["id"]
    assert client.post(f"{API}/admin/users/{me}/reset-password", headers=admin).status_code == 409


def test_reset_password_unlocks_account(client, db_session, admin):
    from app.core.config import get_settings
    register(client)
    for _ in range(get_settings().MAX_LOGIN_ATTEMPTS):
        login(client, password="WrongPassw0rd")
    uid = db_session.query(User).filter_by(email="alice@demo.io").one().id
    tmp = client.post(f"{API}/admin/users/{uid}/reset-password", headers=admin).json()
    assert login(client, password=tmp["data"]["temporary_password"]).status_code == 200


# ---------------- 31. Journal d'audit ----------------

def test_admin_actions_are_written_to_the_audit_log(client, db_session, admin, alice, alice_app):
    uid = db_session.query(User).filter_by(email="alice@demo.io").one().id
    app_id = alice_app["id"]
    client.patch(f"{API}/admin/users/{uid}/status", headers=admin,
                 json={"is_active": False, "reason": "test d'audit"})
    client.patch(f"{API}/admin/users/{uid}/status", headers=admin, json={"is_active": True})
    client.patch(f"{API}/admin/users/{uid}/role", headers=admin, json={"role": "consumer"})
    client.post(f"{API}/admin/users/{uid}/unlock", headers=admin)
    client.post(f"{API}/admin/users/{uid}/revoke-sessions", headers=admin)
    client.post(f"{API}/admin/users/{uid}/reset-password", headers=admin)
    client.patch(f"{API}/admin/apps/{app_id}/status", headers=admin, json={"is_active": False})
    client.patch(f"{API}/admin/apps/{app_id}/plan", headers=admin, json={"plan": "pro"})
    client.put(f"{API}/quotas/{app_id}", headers=admin,
               json={"per_minute": 5, "per_hour": 50, "per_day": 500})
    client.post(f"{API}/admin/apps/{app_id}/revoke-keys", headers=admin)

    r = client.get(f"{API}/admin/audit", headers=admin).json()["data"]
    actions = [i["action"] for i in r["items"]]
    assert actions == ["revoke_all_keys", "update_quota", "change_plan", "suspend_app",
                       "reset_password", "revoke_sessions", "unlock_user", "change_role",
                       "activate_user", "suspend_user"]  # du plus récent au plus ancien
    suspend = r["items"][-1]
    assert suspend["reason"] == "test d'audit" and suspend["admin_email"] == "admin@demo.io"
    assert suspend["target_label"] == "alice@demo.io"
    filtered = client.get(f"{API}/admin/audit", params={"action": "change_plan"}, headers=admin)
    assert filtered.json()["data"]["total"] == 1


def test_audit_log_is_admin_only(client, alice):
    assert client.get(f"{API}/admin/audit", headers=alice).status_code == 403


def test_failed_admin_action_leaves_no_audit_entry(client, admin):
    me = client.get(f"{API}/auth/me", headers=admin).json()["data"]["id"]
    assert client.patch(f"{API}/admin/users/{me}/status", headers=admin,
                        json={"is_active": False}).status_code == 409
    assert client.get(f"{API}/admin/audit", headers=admin).json()["data"]["total"] == 0


# ---------------- 33. Quotas conservés au redémarrage ----------------

def test_quota_counters_survive_a_restart(client, alice, alice_app):
    from app.main import restore_quota_counters
    raw = _key(client, alice, alice_app["id"])["api_key"]
    for _ in range(3):
        assert client.post(SENTIMENT, json={"text": "super"}, headers={"X-API-Key": raw}).status_code == 200
    client.post(SENTIMENT, json={"text": "super"}, headers={"X-API-Key": "sk_mauvaise"})  # non compté
    key = f"app:{alice_app['id']}"
    before = quota_limiter.usage(key, ["minute", "hour", "day"])
    quota_limiter.reset()  # « redémarrage » : la mémoire est vide
    assert quota_limiter.usage(key, ["day"]) == {"day": 0}
    restore_quota_counters()
    assert quota_limiter.usage(key, ["minute", "hour", "day"]) == before == {
        "minute": 3, "hour": 3, "day": 3}


def test_restore_ignores_calls_outside_current_window():
    lim = FixedWindowRateLimiter(clock=lambda: 3600 * 100 + 30)  # 30 s après le début d'une heure
    lim.restore("k", [3600 * 100 + 10, 3600 * 100 - 5, 3600 * 99])
    assert lim.usage("k", ["minute", "hour"]) == {"minute": 1, "hour": 1}


# ---------------- 34. Supprimer une application ----------------

def test_owner_deletes_app_keys_go_and_logs_stay(client, db_session, alice, alice_app):
    raw = _key(client, alice, alice_app["id"])["api_key"]
    client.post(SENTIMENT, json={"text": "super"}, headers={"X-API-Key": raw})
    logs_before = db_session.query(UsageLog).count()
    assert client.delete(f"{API}/apps/{alice_app['id']}", headers=alice).status_code == 204
    assert client.get(f"{API}/apps/{alice_app['id']}", headers=alice).status_code == 404
    assert client.post(SENTIMENT, json={"text": "super"},
                       headers={"X-API-Key": raw}).status_code == 401  # clé supprimée
    db_session.expire_all()
    assert db_session.query(ApiKey).count() == 0
    assert db_session.query(UsageLog).count() >= logs_before  # historique conservé
    # la limite de 10 applications se libère
    assert create_app(client, alice, name="Mon App").status_code == 201


def test_cannot_delete_someone_elses_app(client, alice_app):
    bob = auth_headers(client, "bob@demo.io")
    assert client.delete(f"{API}/apps/{alice_app['id']}", headers=bob).status_code == 404


def test_admin_deletion_is_audited(client, admin, alice_app):
    r = client.delete(f"{API}/apps/{alice_app['id']}", params={"reason": "abus"}, headers=admin)
    assert r.status_code == 204
    item = client.get(f"{API}/admin/audit", headers=admin).json()["data"]["items"][0]
    assert item["action"] == "delete_app" and item["reason"] == "abus"
