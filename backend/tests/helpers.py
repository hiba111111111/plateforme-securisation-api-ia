"""Fonctions utilitaires partagées par les tests."""
from app.core.permissions import Role
from app.core.security import hash_password
from app.models import User

PWD = "Str0ngPassw0rd"
API = "/api/v1"


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def register(client, email="alice@demo.io", password=PWD, **extra):
    return client.post(
        f"{API}/auth/register",
        json={"email": email, "full_name": "Test User", "password": password, **extra},
    )


def login(client, email="alice@demo.io", password=PWD):
    return client.post(f"{API}/auth/login", json={"email": email, "password": password})


def auth_headers(client, email="alice@demo.io", **extra) -> dict:
    """Inscrit (si besoin) puis connecte un utilisateur, retourne l'en-tête Bearer."""
    register(client, email=email, **extra)
    return bearer(login(client, email=email).json()["data"]["access_token"])


def admin_headers(client, db_session, email="admin@demo.io") -> dict:
    db_session.add(
        User(email=email, full_name="Admin", password_hash=hash_password(PWD), role=Role.ADMIN)
    )
    db_session.commit()
    return bearer(login(client, email=email).json()["data"]["access_token"])


def create_app(client, headers, name="Mon App", **extra):
    return client.post(f"{API}/apps", json={"name": name, **extra}, headers=headers)


def create_key(client, headers, app_id, name="cle-test", **extra):
    return client.post(
        f"{API}/keys", json={"application_id": app_id, "name": name, **extra}, headers=headers
    )
