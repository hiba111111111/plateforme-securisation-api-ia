"""Configuration des tests : base SQLite en mémoire isolée, secrets de test,
modèle IA remplacé par un faux modèle déterministe (tests rapides et reproductibles).

Les variables sont définies AVANT l'import de l'application, pour que
les tests ne dépendent jamais du .env du développeur.
"""
import os

os.environ.update(
    {
        "ENVIRONMENT": "test",
        "DATABASE_URL": "sqlite://",
        "JWT_SECRET_KEY": "test-jwt-secret-" + "x" * 40,
        "API_KEY_PEPPER": "test-pepper-" + "y" * 40,
        "ADMIN_EMAIL": "",
        "ADMIN_PASSWORD": "",
        "AI_ENABLED": "false",
        "AUTH_RATE_LIMIT_PER_MINUTE": "1000",
    }
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from ai.sentiment import ModelStatus  # noqa: E402
from app import models  # noqa: E402,F401
from app.api.v1.ai import get_analyzer  # noqa: E402
from app.core import database  # noqa: E402
from app.core.database import Base, get_db  # noqa: E402
from app.core.rate_limiter import auth_ip_limiter, quota_limiter  # noqa: E402
from app.main import app  # noqa: E402


class FakeAnalyzer:
    """Faux modèle : « super/excellent » → positif, « nul/horrible » → négatif."""

    model_name = "fake-sentiment-model"

    def __init__(self, status=ModelStatus.READY, fail=False):
        self.status = status
        self.fail = fail
        self.calls = 0

    def predict(self, text: str) -> dict[str, float]:
        self.calls += 1
        if self.fail:
            raise RuntimeError("boom")
        t = text.lower()
        if any(w in t for w in ("super", "excellent", "great")):
            return {"positive": 0.92, "neutral": 0.05, "negative": 0.03}
        if any(w in t for w in ("nul", "horrible", "bad")):
            return {"positive": 0.02, "neutral": 0.08, "negative": 0.90}
        return {"positive": 0.35, "neutral": 0.40, "negative": 0.25}  # ambigu


@pytest.fixture()
def engine():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)


@pytest.fixture()
def db_session(engine):
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(autouse=True)
def _reset_limiters():
    quota_limiter.reset()
    auth_ip_limiter.reset()
    yield


@pytest.fixture()
def fake_analyzer():
    return FakeAnalyzer()


@pytest.fixture()
def client(db_session, engine, fake_analyzer, monkeypatch):
    # Le middleware de journalisation ouvre ses propres sessions : même base de test
    monkeypatch.setattr(
        database, "SessionLocal", sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    )
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_analyzer] = lambda: fake_analyzer
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
