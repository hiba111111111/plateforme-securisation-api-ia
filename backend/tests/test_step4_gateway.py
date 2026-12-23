"""Étape 4 : passerelle — quotas (429), journalisation sans secrets, limite IP,
en-têtes de sécurité, endpoint IA protégé."""
import pytest

from ai.sentiment import ModelStatus
from app.core.config import get_settings
from app.core.rate_limiter import FixedWindowRateLimiter
from app.models import Quota, UsageLog
from tests.helpers import API, PWD, auth_headers, create_app, create_key, login

SENTIMENT = f"{API}/ai/sentiment"


# ======================= Limiteur (unitaire, horloge simulée) =======================

class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def test_limiter_allows_until_limit_then_blocks():
    lim = FixedWindowRateLimiter(clock=Clock())
    for i in range(3):
        r = lim.hit("k", {"minute": 3})
        assert r.allowed and r.windows[0].remaining == 2 - i
    r = lim.hit("k", {"minute": 3})
    assert not r.allowed and r.exceeded.window == "minute"
    assert "Retry-After" in r.headers()


def test_limiter_refused_call_does_not_consume():
    clock = Clock()
    lim = FixedWindowRateLimiter(clock=clock)
    lim.hit("k", {"minute": 1, "hour": 5})
    for _ in range(10):
        assert not lim.hit("k", {"minute": 1, "hour": 5}).allowed
    assert lim.usage("k", ["minute", "hour"]) == {"minute": 1, "hour": 1}


def test_limiter_window_reset():
    clock = Clock(t=60 * 1000)  # début d'une minute
    lim = FixedWindowRateLimiter(clock=clock)
    lim.hit("k", {"minute": 1})
    assert not lim.hit("k", {"minute": 1}).allowed
    clock.t += 60
    assert lim.hit("k", {"minute": 1}).allowed


def test_limiter_hour_limit_applies_across_minutes():
    clock = Clock(t=3600 * 100)
    lim = FixedWindowRateLimiter(clock=clock)
    limits = {"minute": 2, "hour": 3, "day": 100}
    assert lim.hit("k", limits).allowed
    assert lim.hit("k", limits).allowed
    clock.t += 60
    assert lim.hit("k", limits).allowed
    r = lim.hit("k", limits)
    assert not r.allowed and r.exceeded.window == "hour"


def test_limiter_keys_are_isolated():
    lim = FixedWindowRateLimiter(clock=Clock())
    lim.hit("a", {"minute": 1})
    assert lim.hit("b", {"minute": 1}).allowed


# ======================= Fixtures d'intégration =======================

@pytest.fixture()
def owner(client):
    return auth_headers(client, "owner@demo.io")


@pytest.fixture()
def app_id(client, owner):
    return create_app(client, owner, name="Chatbot").json()["data"]["id"]


@pytest.fixture()
def api_key(client, owner, app_id):
    return create_key(client, owner, app_id).json()["data"]


def call(client, key, text="Ce produit est super !"):
    headers = {"X-API-Key": key} if key else {}
    return client.post(SENTIMENT, json={"text": text}, headers=headers)


def set_quota(db_session, app_id, minute, hour=100, day=1000):
    q = db_session.query(Quota).filter_by(application_id=app_id).one()
    q.per_minute, q.per_hour, q.per_day = minute, hour, day
    db_session.commit()


def logs(db_session):
    db_session.expire_all()
    return db_session.query(UsageLog).order_by(UsageLog.id).all()


# ======================= Endpoint IA protégé =======================

def test_sentiment_success_with_valid_key(client, api_key):
    r = call(client, api_key["api_key"])
    assert r.status_code == 200
    d = r.json()["data"]
    assert d["label"] == "positive" and d["label_fr"] == "positif"
    assert d["confidence"] == 0.92 and d["is_uncertain"] is False
    assert set(d["scores"]) == {"positive", "neutral", "negative"}
    assert d["limitations"] and d["model"] == "fake-sentiment-model"
    assert d["id"] == r.headers["X-Request-ID"]


def test_sentiment_ambiguous_flagged_uncertain(client, api_key):
    d = call(client, api_key["api_key"], "Le colis est arrivé mardi.").json()["data"]
    assert d["is_uncertain"] is True
    assert d["confidence"] < get_settings().AI_CONFIDENCE_THRESHOLD
    assert "humain" in d["interpretation"]


def test_sentiment_without_key(client):
    r = call(client, None)
    assert r.status_code == 401 and r.json()["error"]["code"] == "API_KEY_MISSING"


def test_sentiment_with_invalid_key(client):
    r = call(client, "sk_00000000_" + "a" * 43)
    assert r.status_code == 401 and r.json()["error"]["code"] == "INVALID_API_KEY"


def test_jwt_is_not_accepted_on_api_key_endpoint(client, owner):
    r = client.post(SENTIMENT, json={"text": "super"}, headers=owner)
    assert r.status_code == 401


def test_revoked_key_rejected_immediately(client, owner, api_key):
    assert call(client, api_key["api_key"]).status_code == 200
    client.delete(f"{API}/keys/{api_key['key']['id']}", headers=owner)
    r = call(client, api_key["api_key"])
    assert r.status_code == 401 and r.json()["error"]["code"] == "API_KEY_REVOKED"


@pytest.mark.parametrize(
    "payload",
    [{"text": ""}, {"text": "    "}, {"text": "12345 !!!"}, {"text": "a" * 2001}, {},
     {"text": "ok super", "extra": 1}, {"text": 42}],
)
def test_sentiment_input_validation(client, api_key, payload):
    r = client.post(SENTIMENT, json=payload, headers={"X-API-Key": api_key["api_key"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_model_loading_returns_503(client, api_key, fake_analyzer):
    fake_analyzer.status = ModelStatus.LOADING
    r = call(client, api_key["api_key"])
    assert r.status_code == 503 and r.headers["Retry-After"] == "30"


def test_model_failure_returns_503(client, api_key, fake_analyzer):
    fake_analyzer.fail = True
    r = call(client, api_key["api_key"])
    assert r.status_code == 503 and r.json()["error"]["code"] == "AI_SERVICE_UNAVAILABLE"


def test_ai_info_public(client):
    r = client.get(f"{API}/ai/info")
    assert r.status_code == 200 and r.json()["data"]["limitations"]


# ======================= Quotas =======================

def test_quota_respected_then_429(client, db_session, app_id, api_key, fake_analyzer):
    set_quota(db_session, app_id, minute=3)
    for i in range(3):
        r = call(client, api_key["api_key"])
        assert r.status_code == 200
        assert r.headers["X-RateLimit-Remaining"] == str(2 - i)

    r = call(client, api_key["api_key"])
    assert r.status_code == 429
    body = r.json()["error"]
    assert body["code"] == "QUOTA_EXCEEDED" and body["details"][0]["window"] == "minute"
    assert int(r.headers["Retry-After"]) >= 1
    assert r.headers["X-RateLimit-Remaining"] == "0"
    assert fake_analyzer.calls == 3  # le modèle n'est PAS appelé au-delà du quota


def test_quota_is_per_application(client, db_session, owner, app_id, api_key):
    set_quota(db_session, app_id, minute=1)
    other_app = create_app(client, owner, name="Autre").json()["data"]["id"]
    other_key = create_key(client, owner, other_app).json()["data"]["api_key"]
    assert call(client, api_key["api_key"]).status_code == 200
    assert call(client, api_key["api_key"]).status_code == 429
    assert call(client, other_key).status_code == 200


def test_quota_shared_by_all_keys_of_an_app(client, db_session, owner, app_id, api_key):
    set_quota(db_session, app_id, minute=1)
    second = create_key(client, owner, app_id, name="k2").json()["data"]["api_key"]
    assert call(client, api_key["api_key"]).status_code == 200
    assert call(client, second).status_code == 429  # pas de contournement en multipliant les clés


def test_quota_change_takes_effect_immediately(client, db_session, app_id, api_key):
    set_quota(db_session, app_id, minute=1)
    call(client, api_key["api_key"])
    assert call(client, api_key["api_key"]).status_code == 429
    set_quota(db_session, app_id, minute=5)
    assert call(client, api_key["api_key"]).status_code == 200


# ======================= Limite par IP & taille =======================

def test_login_rate_limited_per_ip(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "AUTH_RATE_LIMIT_PER_MINUTE", 3)
    # Horloge figée : les 4 appels restent dans la même minute (sinon test instable)
    from app.core.rate_limiter import auth_ip_limiter
    monkeypatch.setattr(auth_ip_limiter, "_clock", lambda: 60.0 * 1_000_000 + 1)
    for _ in range(3):
        assert login(client, email="x@demo.io", password="Wrong1234AB").status_code == 401
    r = login(client, email="other@demo.io", password=PWD)  # autre compte, même IP
    assert r.status_code == 429 and r.json()["error"]["code"] == "TOO_MANY_REQUESTS"


def test_payload_too_large(client, api_key):
    big = "a" * (get_settings().MAX_BODY_BYTES + 10)
    r = client.post(SENTIMENT, content=big, headers={
        "X-API-Key": api_key["api_key"], "Content-Type": "application/json"})
    assert r.status_code == 413 and r.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


# ======================= En-têtes =======================

def test_security_and_timing_headers(client, api_key):
    r = call(client, api_key["api_key"])
    for h in ("X-Request-ID", "X-Response-Time", "X-Content-Type-Options", "X-Frame-Options"):
        assert h in r.headers
    assert r.headers["Cache-Control"] == "no-store"
    timing = r.headers["Server-Timing"]
    assert "gateway;dur=" in timing and "inference;dur=" in timing and "total;dur=" in timing


# ======================= Journalisation =======================

def test_successful_ai_call_is_logged(client, db_session, app_id, api_key):
    call(client, api_key["api_key"])
    log = [entry for entry in logs(db_session) if entry.endpoint == "/api/v1/ai/sentiment"][-1]
    assert log.status_code == 200 and log.method == "POST"
    assert log.application_id == app_id and log.key_prefix == api_key["key"]["prefix"]
    assert log.auth_method == "api_key" and log.user_id is not None
    assert log.duration_ms > 0 and log.gateway_ms is not None and log.inference_ms is not None
    assert log.error_code is None


def test_refusals_are_logged_with_reason(client, db_session, owner, app_id, api_key):
    set_quota(db_session, app_id, minute=1)
    call(client, api_key["api_key"])
    call(client, api_key["api_key"])  # 429
    client.delete(f"{API}/keys/{api_key['key']['id']}", headers=owner)
    call(client, api_key["api_key"])  # révoquée
    call(client, None)  # absente

    ai_logs = [entry for entry in logs(db_session) if entry.endpoint == "/api/v1/ai/sentiment"]
    assert [(entry.status_code, entry.error_code) for entry in ai_logs] == [
        (200, None), (429, "QUOTA_EXCEEDED"), (401, "API_KEY_REVOKED"), (401, "API_KEY_MISSING")
    ]
    # La clé révoquée reste rattachée à son application (traçabilité)
    assert ai_logs[2].application_id == app_id
    assert ai_logs[3].application_id is None


def test_jwt_calls_logged_with_route_template(client, db_session, owner, api_key):
    client.delete(f"{API}/keys/{api_key['key']['id']}", headers=owner)
    log = logs(db_session)[-1]
    assert log.endpoint == "/api/v1/keys/{key_id}"
    assert log.auth_method == "jwt" and log.user_id is not None and log.status_code == 204


def test_no_secret_or_user_text_in_usage_logs(client, db_session, owner, app_id):
    secret_text = "Mon texte confidentiel est super"
    tokens = login(client, email="owner@demo.io").json()["data"]
    raw = create_key(client, owner, app_id).json()["data"]["api_key"]
    call(client, raw, secret_text)
    client.post(f"{API}/auth/refresh", json={"refresh_token": tokens["refresh_token"]})

    dump = " ".join(
        str(getattr(entry, c.name)) for entry in logs(db_session) for c in UsageLog.__table__.columns
    )
    for secret in (raw, tokens["access_token"], tokens["refresh_token"], PWD, secret_text):
        assert secret not in dump
