"""Dépendance de passerelle pour les services protégés par clé API :
authentification de la clé → contrôle du quota de l'application.
"""
import time

from fastapi import Depends, Request, Security
from fastapi.security import APIKeyHeader
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.plans import PLAN_LIMITS
from app.core.rate_limiter import quota_limiter
from app.core.responses import AppError
from app.models import ApiKey
from app.services.api_key_service import ApiKeyService

_api_key_header = APIKeyHeader(
    name="X-API-Key", auto_error=False, description="Clé API de l'application (sk_...)"
)

WINDOW_FR = {"minute": "minute", "hour": "heure", "day": "jour"}


def require_api_key(
    request: Request,
    raw_key: str | None = Security(_api_key_header),
    db: Session = Depends(get_db),
) -> ApiKey:
    start = time.perf_counter()
    state = request.state
    state.auth_method = "api_key"

    service = ApiKeyService(db)
    try:
        key = service.authenticate(raw_key)
    finally:
        # Même en cas de refus (clé révoquée/expirée), on rattache l'appel à
        # l'application si la clé a été formellement identifiée (hash valide).
        identified = service.identified_key
        if identified is not None:
            state.user_id = identified.application.owner_id
            state.application_id = identified.application_id
            state.key_prefix = identified.prefix
        state.gateway_ms = (time.perf_counter() - start) * 1000

    app = key.application
    quota = app.quota or PLAN_LIMITS[app.plan]
    result = quota_limiter.hit(
        f"app:{app.id}",
        {"minute": quota.per_minute, "hour": quota.per_hour, "day": quota.per_day},
    )
    state.rate_limit_headers = result.headers()
    state.quota_result = result  # pour rendre l'appel si le service échoue (503)
    # Termine la transaction : la connexion retourne au pool AVANT l'inférence.
    # Sinon chaque requête garde une connexion pendant qu'elle attend le modèle,
    # et le pool s'épuise sous charge (mesuré : passerelle 5 ms → 200 ms à 20 utilisateurs).
    db.commit()
    state.gateway_ms = (time.perf_counter() - start) * 1000

    if not result.allowed:
        w = result.exceeded
        raise AppError(
            429,
            "QUOTA_EXCEEDED",
            f"Quota par {WINDOW_FR[w.window]} dépassé ({w.limit} appels).",
            details=[{"window": w.window, "limit": w.limit, "reset_at": w.reset_at}],
            headers=result.headers(),
        )
    return key
