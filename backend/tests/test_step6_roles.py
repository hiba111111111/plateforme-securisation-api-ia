"""Étape 6 : distinction des rôles consommateur / développeur / admin."""
import pytest

from app.core.permissions import ROLE_PERMISSIONS, Permission, Role, has_permission
from tests.helpers import API, admin_headers, auth_headers, create_app, create_key, login, register


@pytest.fixture()
def consumer(client):
    return auth_headers(client, "conso@demo.io")


@pytest.fixture()
def developer(client):
    return auth_headers(client, "dev@demo.io", role="developer")


def test_matrix_is_strictly_hierarchical():
    consumer = ROLE_PERMISSIONS[Role.CONSUMER]
    developer = ROLE_PERMISSIONS[Role.DEVELOPER]
    admin = ROLE_PERMISSIONS[Role.ADMIN]
    assert consumer < developer < admin  # inclusions strictes
    assert developer - consumer == {
        Permission.DOCS_READ, Permission.METRICS_READ_OWN, Permission.LOGS_READ_OWN
    }


@pytest.mark.parametrize("perm", [Permission.DOCS_READ, Permission.METRICS_READ_OWN,
                                  Permission.LOGS_READ_OWN])
def test_consumer_lacks_developer_permissions(perm):
    assert not has_permission(Role.CONSUMER, perm)
    assert has_permission(Role.DEVELOPER, perm)


def test_me_exposes_permissions(client, consumer, developer):
    c = client.get(f"{API}/auth/me", headers=consumer).json()["data"]["permissions"]
    d = client.get(f"{API}/auth/me", headers=developer).json()["data"]["permissions"]
    assert "logs:read:own" not in c and "logs:read:own" in d
    assert "user:manage" not in d


def test_login_response_includes_permissions(client):
    register(client, "x@demo.io", role="developer")
    assert "docs:read" in login(client, "x@demo.io").json()["data"]["user"]["permissions"]


# ---------------- Consommateur ----------------

def test_consumer_can_manage_apps_and_keys(client, consumer):
    app_id = create_app(client, consumer).json()["data"]["id"]
    key = create_key(client, consumer, app_id).json()["data"]
    assert key["api_key"].startswith("sk_")
    assert client.delete(f"{API}/keys/{key['key']['id']}", headers=consumer).status_code == 204


def test_consumer_gets_usage_summary_only(client, consumer):
    create_app(client, consumer)
    d = client.get(f"{API}/usage", headers=consumer).json()["data"]
    assert d["detail_level"] == "summary"
    assert "totals" in d and "applications" in d and "refusals_by_reason" in d
    assert "latency_ms" not in d and "by_endpoint" not in d
    assert d["applications"][0]["quota"]["minute"]["limit"] == 10


def test_consumer_cannot_read_logs(client, consumer):
    r = client.get(f"{API}/usage/logs", headers=consumer)
    assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN"


def test_consumer_cannot_read_docs(client, consumer):
    assert client.get(f"{API}/docs/openapi", headers=consumer).status_code == 403


# ---------------- Développeur ----------------

def test_developer_gets_full_metrics(client, developer):
    create_app(client, developer)
    d = client.get(f"{API}/usage", headers=developer).json()["data"]
    assert d["detail_level"] == "full"
    assert "latency_ms" in d and "by_endpoint" in d


def test_developer_reads_logs_and_docs(client, developer):
    assert client.get(f"{API}/usage/logs", headers=developer).status_code == 200
    r = client.get(f"{API}/docs/openapi", headers=developer)
    assert r.status_code == 200
    paths = r.json()["data"]["paths"]
    assert "/api/v1/ai/sentiment" in paths and "/api/v1/keys" in paths


def test_developer_is_not_admin(client, developer):
    for path in ("/admin/stats", "/admin/users", "/usage?scope=all"):
        assert client.get(f"{API}{path}", headers=developer).status_code == 403


def test_docs_require_auth(client):
    assert client.get(f"{API}/docs/openapi").status_code == 401


# ---------------- Admin ----------------

def test_admin_has_full_access(client, db_session):
    admin = admin_headers(client, db_session)
    for path in ("/usage/logs?scope=all", "/docs/openapi", "/admin/stats"):
        assert client.get(f"{API}{path}", headers=admin).status_code == 200
    assert client.get(f"{API}/usage?scope=all", headers=admin).json()["data"]["detail_level"] == "full"
