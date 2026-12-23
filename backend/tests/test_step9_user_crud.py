"""Étape 9 : CRUD des utilisateurs par l'administrateur (créer, lire, modifier, supprimer)."""
import pytest

from app.models import ApiKey, Application, AuditLog, UsageLog, User
from tests.helpers import API, admin_headers, bearer, auth_headers, create_app, create_key, login

USERS = f"{API}/admin/users"


@pytest.fixture()
def admin(client, db_session):
    return admin_headers(client, db_session)


def _admin_id(db_session):
    return db_session.query(User).filter_by(email="admin@demo.io").one().id


def _new(client, admin, email="bob@demo.io", **extra):
    return client.post(USERS, json={"email": email, "full_name": "Bob Martin", **extra}, headers=admin)


# ---------------- Créer ----------------

def test_admin_creates_user_with_temporary_password(client, admin, db_session):
    r = _new(client, admin, role="developer")
    assert r.status_code == 201
    assert r.headers["cache-control"] == "no-store"
    data = r.json()["data"]
    assert data["user"]["email"] == "bob@demo.io" and data["user"]["role"] == "developer"
    temp = data["temporary_password"]
    assert login(client, "bob@demo.io", temp).status_code == 200  # le compte fonctionne
    user = db_session.query(User).filter_by(email="bob@demo.io").one()
    assert temp not in user.password_hash  # jamais stocké en clair
    row = db_session.query(AuditLog).filter_by(action="create_user").one()
    assert row.target_id == user.id and row.details == "role=developer"


def test_admin_can_create_another_admin(client, admin):
    r = _new(client, admin, email="chef@demo.io", role="admin")
    assert r.status_code == 201 and r.json()["data"]["user"]["role"] == "admin"


def test_create_user_email_is_normalized_and_unique(client, admin):
    assert _new(client, admin, email="  Bob@Demo.IO ").json()["data"]["user"]["email"] == "bob@demo.io"
    r = _new(client, admin, email="BOB@demo.io")
    assert r.status_code == 409 and r.json()["error"]["code"] == "EMAIL_ALREADY_EXISTS"


@pytest.mark.parametrize("body", [
    {"email": "pas-un-email", "full_name": "Bob Martin"},
    {"email": "bob@demo.io", "full_name": "[lien](http://x)"},
    {"email": "bob@demo.io", "full_name": "Bob", "password": "Impose1234X"},  # champ refusé
    {"email": "bob@demo.io", "full_name": "Bob", "role": "superadmin"},
])
def test_create_user_validation(client, admin, body):
    assert client.post(USERS, json=body, headers=admin).status_code == 422


def test_non_admin_cannot_manage_users(client):
    dev = auth_headers(client, "dev@demo.io", role="developer")
    assert _new(client, dev).status_code == 403
    assert client.patch(f"{USERS}/1", json={"full_name": "X Y"}, headers=dev).status_code == 403
    assert client.delete(f"{USERS}/1", headers=dev).status_code == 403
    assert client.get(f"{USERS}/1", headers=dev).status_code == 403


# ---------------- Lire ----------------

def test_get_user_detail_and_404(client, admin):
    uid = _new(client, admin).json()["data"]["user"]["id"]
    r = client.get(f"{USERS}/{uid}", headers=admin)
    assert r.status_code == 200 and r.json()["data"]["full_name"] == "Bob Martin"
    assert "password_hash" not in r.json()["data"]
    assert client.get(f"{USERS}/999999", headers=admin).status_code == 404


# ---------------- Modifier ----------------

def test_admin_updates_name_and_email(client, admin, db_session):
    uid = _new(client, admin).json()["data"]["user"]["id"]
    r = client.patch(f"{USERS}/{uid}", json={"full_name": "Robert Martin", "email": "Robert@Demo.io"},
                     headers=admin)
    assert r.status_code == 200
    assert r.json()["data"]["full_name"] == "Robert Martin"
    assert r.json()["data"]["email"] == "robert@demo.io"
    row = db_session.query(AuditLog).filter_by(action="update_user").one()
    assert "bob@demo.io -> robert@demo.io" in row.details and "Robert Martin" in row.details


def test_update_to_existing_email_is_409(client, admin):
    uid = _new(client, admin).json()["data"]["user"]["id"]
    _new(client, admin, email="carol@demo.io")
    r = client.patch(f"{USERS}/{uid}", json={"email": "carol@demo.io"}, headers=admin)
    assert r.status_code == 409 and r.json()["error"]["code"] == "EMAIL_ALREADY_EXISTS"


def test_update_requires_a_field(client, admin):
    uid = _new(client, admin).json()["data"]["user"]["id"]
    assert client.patch(f"{USERS}/{uid}", json={}, headers=admin).status_code == 422
    assert client.patch(f"{USERS}/{uid}", json={"role": "admin"}, headers=admin).status_code == 422


def test_update_without_change_is_not_audited(client, admin, db_session):
    uid = _new(client, admin).json()["data"]["user"]["id"]
    assert client.patch(f"{USERS}/{uid}", json={"full_name": "Bob Martin"}, headers=admin).status_code == 200
    assert db_session.query(AuditLog).filter_by(action="update_user").count() == 0


def test_admin_can_rename_self_but_not_change_own_email(client, admin, db_session):
    me = _admin_id(db_session)
    assert client.patch(f"{USERS}/{me}", json={"full_name": "Chef Sécurité"}, headers=admin).status_code == 200
    r = client.patch(f"{USERS}/{me}", json={"email": "autre@demo.io"}, headers=admin)
    assert r.status_code == 409 and r.json()["error"]["code"] == "CANNOT_MODIFY_SELF"


def test_user_logs_in_with_new_email(client, admin):
    r = _new(client, admin)
    uid, temp = r.json()["data"]["user"]["id"], r.json()["data"]["temporary_password"]
    client.patch(f"{USERS}/{uid}", json={"email": "bob2@demo.io"}, headers=admin)
    assert login(client, "bob@demo.io", temp).status_code == 401
    assert login(client, "bob2@demo.io", temp).status_code == 200


# ---------------- Supprimer ----------------

def test_admin_deletes_user_with_apps_keeps_logs(client, admin, db_session):
    dev = auth_headers(client, "dev@demo.io", role="developer")
    app_id = create_app(client, dev).json()["data"]["id"]
    create_key(client, dev, app_id)
    uid = db_session.query(User).filter_by(email="dev@demo.io").one().id
    db_session.add(UsageLog(request_id="r1", user_id=uid, application_id=app_id, endpoint="/x",
                            method="GET", status_code=200, duration_ms=1.0, auth_method="jwt"))
    db_session.commit()

    r = client.delete(f"{USERS}/{uid}", params={"reason": "compte de test"}, headers=admin)
    assert r.status_code == 204
    db_session.expire_all()
    assert db_session.get(User, uid) is None
    assert db_session.query(Application).count() == 0 and db_session.query(ApiKey).count() == 0
    log = db_session.query(UsageLog).filter_by(request_id="r1").one()  # l'historique reste, anonymisé
    assert log.user_id is None and log.application_id is None
    row = db_session.query(AuditLog).filter_by(action="delete_user").one()
    assert row.reason == "compte de test" and row.target_label == "dev@demo.io"
    assert "1 application(s)" in row.details
    # le jeton du compte supprimé ne fonctionne plus
    assert client.get(f"{API}/auth/me", headers=dev).status_code == 401


def test_admin_cannot_delete_self(client, admin, db_session):
    r = client.delete(f"{USERS}/{_admin_id(db_session)}", headers=admin)
    assert r.status_code == 409 and r.json()["error"]["code"] == "CANNOT_MODIFY_SELF"


def test_delete_unknown_user_is_404(client, admin):
    assert client.delete(f"{USERS}/999999", headers=admin).status_code == 404


def test_deleted_user_email_can_be_reused(client, admin):
    uid = _new(client, admin).json()["data"]["user"]["id"]
    client.delete(f"{USERS}/{uid}", headers=admin)
    assert _new(client, admin).status_code == 201


def test_audit_of_deleted_admin_is_kept(client, admin, db_session):
    r = _new(client, admin, email="chef@demo.io", role="admin")
    chef_id, temp = r.json()["data"]["user"]["id"], r.json()["data"]["temporary_password"]
    chef = bearer(login(client, "chef@demo.io", temp).json()["data"]["access_token"])
    other = _new(client, chef, email="eve@demo.io").json()["data"]["user"]["id"]
    assert client.delete(f"{USERS}/{chef_id}", headers=admin).status_code == 204
    db_session.expire_all()
    row = db_session.query(AuditLog).filter_by(action="create_user", target_id=other).one()
    assert row.admin_id is None and row.admin_email == "chef@demo.io"  # la trace survit

