"""Étape 7 : les routes de benchmark n'existent pas par défaut et sont interdites
en production ; lorsqu'elles sont activées, seule la paire protégée exige une clé."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api.v1 import bench
from app.api.v1.ai import get_analyzer
from app.core.config import Settings
from app.core.database import get_db
from app.core.responses import register_exception_handlers
from tests.helpers import API, auth_headers, create_app, create_key


@pytest.mark.parametrize("method, path", [
    ("get", "/bench/ping"), ("get", "/bench/ping-protected"), ("post", "/bench/sentiment"),
])
def test_bench_routes_absent_by_default(client, method, path):
    assert getattr(client, method)(f"{API}{path}").status_code == 404


def test_benchmark_mode_forbidden_in_production():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ENVIRONMENT="production", BENCHMARK_MODE=True,
                 JWT_SECRET_KEY="j" * 40, API_KEY_PEPPER="p" * 40)


@pytest.fixture()
def bench_client(client, db_session, fake_analyzer):
    """Application isolée incluant le routeur de benchmark (l'app principale reste intacte)."""
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(bench.router, prefix=API)

    @app.middleware("http")
    async def _request_id(request, call_next):  # rôle normalement tenu par la passerelle
        request.state.request_id = "bench-test"
        return await call_next(request)

    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_analyzer] = lambda: fake_analyzer
    return TestClient(app)


def test_bench_pairs_differ_only_by_access_control(client, bench_client):
    owner = auth_headers(client, "bench@demo.io")
    app_id = create_app(client, owner, name="Bench").json()["data"]["id"]
    raw = create_key(client, owner, app_id).json()["data"]["api_key"]

    assert bench_client.get(f"{API}/bench/ping").status_code == 200
    assert bench_client.get(f"{API}/bench/ping-protected").status_code == 401
    r = bench_client.get(f"{API}/bench/ping-protected", headers={"X-API-Key": raw})
    assert r.status_code == 200 and "X-RateLimit-Remaining" not in r.headers  # posés par le middleware

    r = bench_client.post(f"{API}/bench/sentiment", json={"text": "super"})
    assert r.status_code == 200 and r.json()["data"]["label"] == "positive"


def test_last_used_at_written_at_most_once_per_minute(client, db_session):
    """Optimisation issue du test de charge : pas d'écriture en base à chaque appel."""
    from datetime import timedelta

    from app.core.timeutils import utcnow
    from app.models import ApiKey
    from app.services.api_key_service import ApiKeyService

    owner = auth_headers(client, "lu@demo.io")
    app_id = create_app(client, owner, name="LastUsed").json()["data"]["id"]
    raw = create_key(client, owner, app_id).json()["data"]["api_key"]
    service = ApiKeyService(db_session)

    first = service.authenticate(raw).last_used_at
    assert service.authenticate(raw).last_used_at == first  # < 60 s : inchangé

    key = db_session.query(ApiKey).one()
    key.last_used_at = utcnow() - timedelta(seconds=61)
    db_session.commit()
    assert service.authenticate(raw).last_used_at > first  # > 60 s : mis à jour
