"""Étape 2 : inscription, connexion, JWT, refresh avec rotation, force brute, suspension."""
import logging
from datetime import timedelta

import jwt
import pytest

from app.core.config import get_settings
from app.core.permissions import Role
from app.core.security import create_access_token
from app.core.timeutils import utcnow
from app.models import RefreshToken, User
from app.services.bootstrap import ensure_admin

PWD = "Str0ngPassw0rd"
REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"
REFRESH = "/api/v1/auth/refresh"
LOGOUT = "/api/v1/auth/logout"
ME = "/api/v1/auth/me"


def register(client, email="alice@demo.io", password=PWD, **extra):
    return client.post(
        REGISTER, json={"email": email, "full_name": "Alice", "password": password, **extra}
    )


def login(client, email="alice@demo.io", password=PWD):
    return client.post(LOGIN, json={"email": email, "password": password})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def tokens(client):
    register(client)
    return login(client).json()["data"]


# ---------------- Inscription ----------------

def test_register_success_hashes_password(client, db_session):
    r = register(client, email="  Alice@Demo.IO ")
    assert r.status_code == 201
    data = r.json()["data"]
    assert data["email"] == "alice@demo.io"  # normalisé
    assert data["role"] == "consumer"
    assert "password" not in str(data) and "hash" not in str(data)
    user = db_session.query(User).one()
    assert user.password_hash.startswith("$argon2id$")
    assert PWD not in user.password_hash


def test_register_developer_role_allowed(client):
    assert register(client, role="developer").json()["data"]["role"] == "developer"


def test_register_admin_role_forbidden(client):
    r = register(client, role="admin")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_register_duplicate_email_conflict(client):
    register(client)
    r = register(client, email="ALICE@demo.io")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "EMAIL_ALREADY_EXISTS"


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "not-an-email", "full_name": "A B", "password": PWD},
        {"email": "a@demo.io", "full_name": "A B", "password": "short1A"},
        {"email": "a@demo.io", "full_name": "A B", "password": "alllowercase123"},
        {"email": "a@demo.io", "full_name": "A B", "password": "x" * 200 + "A1"},
        {"email": "a@demo.io", "full_name": " ", "password": PWD},
        {"email": "a@demo.io", "password": PWD},  # champ manquant
        {"email": "a@demo.io", "full_name": "A B", "password": PWD, "is_active": False},
    ],
)
def test_register_validation_errors(client, payload):
    r = client.post(REGISTER, json=payload)
    assert r.status_code == 422
    body = r.json()
    assert body["success"] is False and body["error"]["details"]
    # le mot de passe saisi n'est jamais renvoyé dans l'erreur
    assert PWD not in r.text


# ---------------- Connexion & JWT ----------------

def test_login_valid_returns_tokens(tokens):
    assert tokens["token_type"] == "bearer"
    assert tokens["expires_in"] == get_settings().ACCESS_TOKEN_EXPIRE_MINUTES * 60
    assert tokens["access_token"] and tokens["refresh_token"]
    assert tokens["user"]["email"] == "alice@demo.io"


def test_login_wrong_password_and_unknown_email_same_response(client):
    register(client)
    r1 = login(client, password="WrongPassw0rd")
    r2 = login(client, email="nobody@demo.io")
    assert r1.status_code == r2.status_code == 401
    assert r1.json()["error"] == r2.json()["error"]


def test_me_with_valid_token(client, tokens):
    r = client.get(ME, headers=bearer(tokens["access_token"]))
    assert r.status_code == 200
    assert r.json()["data"]["email"] == "alice@demo.io"


def test_me_without_token(client):
    r = client.get(ME)
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == "Bearer"


def test_me_with_garbage_token(client):
    r = client.get(ME, headers=bearer("not.a.jwt"))
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "INVALID_TOKEN"


def test_expired_jwt_rejected(client, db_session, tokens):
    user = db_session.query(User).one()
    expired, _ = create_access_token(user.id, user.role.value, expires_delta=timedelta(seconds=-1))
    r = client.get(ME, headers=bearer(expired))
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "TOKEN_EXPIRED"


def test_tampered_jwt_rejected(client, tokens):
    # Signé avec une autre clé et rôle modifié en admin
    payload = jwt.decode(tokens["access_token"], options={"verify_signature": False})
    payload["role"] = "admin"
    forged = jwt.encode(payload, "attacker-secret-" + "z" * 40, algorithm="HS256")
    assert client.get(ME, headers=bearer(forged)).status_code == 401


def test_alg_none_jwt_rejected(client, tokens):
    payload = jwt.decode(tokens["access_token"], options={"verify_signature": False})
    unsigned = jwt.encode(payload, key=None, algorithm="none")
    assert client.get(ME, headers=bearer(unsigned)).status_code == 401


def test_refresh_token_cannot_be_used_as_access_token(client, tokens):
    assert client.get(ME, headers=bearer(tokens["refresh_token"])).status_code == 401


# ---------------- Force brute ----------------

def test_account_locked_after_max_failed_attempts(client, db_session):
    register(client)
    max_attempts = get_settings().MAX_LOGIN_ATTEMPTS
    for _ in range(max_attempts):
        assert login(client, password="WrongPassw0rd").status_code == 401

    # Même le BON mot de passe est refusé pendant le verrouillage
    r = login(client)
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "ACCOUNT_LOCKED"
    assert int(r.headers["Retry-After"]) > 0

    # Fin du verrouillage (verrou porté par le couple e-mail + IP) → connexion possible
    from app.models import LoginFailure
    user = db_session.query(User).one()
    for row in db_session.query(LoginFailure).all():
        row.locked_until = utcnow() - timedelta(seconds=1)
    db_session.commit()
    assert login(client).status_code == 200
    db_session.refresh(user)
    assert user.failed_login_attempts == 0


# ---------------- Refresh : rotation & réutilisation ----------------

def test_refresh_rotates_tokens(client, tokens):
    r = client.post(REFRESH, json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 200
    new = r.json()["data"]
    assert new["refresh_token"] != tokens["refresh_token"]
    assert client.get(ME, headers=bearer(new["access_token"])).status_code == 200


def test_refresh_token_reuse_revokes_whole_family(client, tokens):
    old = tokens["refresh_token"]
    new = client.post(REFRESH, json={"refresh_token": old}).json()["data"]["refresh_token"]

    # Un attaquant rejoue l'ancien jeton → refusé ...
    assert client.post(REFRESH, json={"refresh_token": old}).status_code == 401
    # ... et le jeton légitime le plus récent est aussi révoqué par précaution
    assert client.post(REFRESH, json={"refresh_token": new}).status_code == 401


def test_expired_refresh_token_rejected(client, db_session, tokens):
    rt = db_session.query(RefreshToken).one()
    rt.expires_at = utcnow() - timedelta(seconds=1)
    db_session.commit()
    r = client.post(REFRESH, json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 401


def test_refresh_tokens_stored_hashed(db_session, tokens):
    rt = db_session.query(RefreshToken).one()
    assert rt.token_hash != tokens["refresh_token"]
    assert len(rt.token_hash) == 64


def test_logout_revokes_refresh_token(client, tokens):
    r = client.post(
        LOGOUT,
        json={"refresh_token": tokens["refresh_token"]},
        headers=bearer(tokens["access_token"]),
    )
    assert r.status_code == 204
    assert client.post(REFRESH, json={"refresh_token": tokens["refresh_token"]}).status_code == 401


# ---------------- Suspension ----------------

def test_suspended_user_blocked_immediately(client, db_session, tokens):
    user = db_session.query(User).one()
    user.is_active = False
    db_session.commit()
    # Le JWT est encore valide cryptographiquement, mais l'accès est coupé tout de suite
    r = client.get(ME, headers=bearer(tokens["access_token"]))
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "ACCOUNT_DISABLED"
    assert login(client).status_code == 403
    assert client.post(REFRESH, json={"refresh_token": tokens["refresh_token"]}).status_code == 403


# ---------------- Admin initial ----------------

def test_bootstrap_admin_is_idempotent(db_session, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "ADMIN_EMAIL", "root@demo.io")
    monkeypatch.setattr(s, "ADMIN_PASSWORD", "AdminPassw0rd!")
    a1 = ensure_admin(db_session)
    a2 = ensure_admin(db_session)
    assert a1.id == a2.id and a1.role == Role.ADMIN
    assert db_session.query(User).count() == 1


# ---------------- Aucun secret dans les logs ----------------

def test_no_secret_in_logs(client, caplog):
    caplog.set_level(logging.DEBUG)
    register(client)
    pair = login(client).json()["data"]
    login(client, password="WrongPassw0rd")
    client.post(REFRESH, json={"refresh_token": pair["refresh_token"]})
    logs = caplog.text
    assert PWD not in logs
    assert "WrongPassw0rd" not in logs
    assert pair["access_token"] not in logs
    assert pair["refresh_token"] not in logs
