"""Services intelligents exposés derrière la passerelle (clé API + quota)."""
import logging
import threading
import time

from fastapi import APIRouter, Depends, Request

from ai.sentiment import LABELS_FR, LIMITATIONS, ModelStatus, SentimentAnalyzer, build_prediction
from app.api.gateway import require_api_key
from app.core.config import get_settings
from app.core.rate_limiter import quota_limiter
from app.core.responses import AppError, success
from app.models import ApiKey
from schemas.ai import SentimentRequest

router = APIRouter(prefix="/ai", tags=["Services IA"])
logger = logging.getLogger("apisec.ai")

# Appels IA en même temps (en cours + en attente). Au-delà : 503 immédiat, pour garder
# des threads libres (Starlette en a 40) pour le portail et /health.
MAX_CONCURRENT_AI = 25
_slots = threading.BoundedSemaphore(MAX_CONCURRENT_AI)


def get_analyzer(request: Request) -> SentimentAnalyzer | None:
    return getattr(request.app.state, "analyzer", None)


@router.post(
    "/sentiment",
    summary="Analyse de sentiment (protégé : X-API-Key + quota)",
    responses={
        401: {"description": "Clé absente, invalide, expirée ou révoquée"},
        403: {"description": "Application ou compte suspendu"},
        429: {"description": "Quota dépassé"},
        503: {"description": "Modèle IA indisponible"},
    },
)
def analyze_sentiment(
    data: SentimentRequest,
    request: Request,
    _key: ApiKey = Depends(require_api_key),
    analyzer: SentimentAnalyzer | None = Depends(get_analyzer),
):
    try:
        return run_sentiment(data, request, analyzer)
    except AppError as exc:
        result = getattr(request.state, "quota_result", None)
        if exc.status_code == 503 and result is not None:
            quota_limiter.refund(result)  # service indisponible : l'appel n'est pas décompté
        raise


def run_sentiment(
    data: SentimentRequest, request: Request, analyzer: SentimentAnalyzer | None
):
    """Inférence + mise en forme. Partagé avec la route de benchmark non protégée,
    pour que la seule différence mesurée soit le contrôle d'accès."""
    if analyzer is None or analyzer.status != ModelStatus.READY:
        loading = analyzer is not None and analyzer.status == ModelStatus.LOADING
        raise AppError(
            503,
            "AI_SERVICE_UNAVAILABLE",
            "Modèle IA en cours de chargement, réessayez dans un instant."
            if loading
            else "Service IA indisponible.",
            headers={"Retry-After": "30"} if loading else None,
        )

    settings = get_settings()
    if not _slots.acquire(blocking=False):
        raise AppError(503, "AI_SERVICE_BUSY", "Service IA surchargé, réessayez.",
                       headers={"Retry-After": "2"})
    start = time.perf_counter()
    try:
        if hasattr(analyzer, "predict_timed"):
            scores, queue_ms, inference_ms = analyzer.predict_timed(data.text)
            request.state.queue_ms = queue_ms
        else:
            scores = analyzer.predict(data.text)
            inference_ms = (time.perf_counter() - start) * 1000
    except Exception:
        logger.exception("Échec de l'inférence")  # le texte analysé n'est jamais journalisé
        raise AppError(503, "AI_SERVICE_UNAVAILABLE", "Erreur du service IA.")
    finally:
        _slots.release()
    request.state.inference_ms = inference_ms  # calcul pur, hors file d'attente

    prediction = build_prediction(
        scores, settings.AI_CONFIDENCE_THRESHOLD, analyzer.model_name, inference_ms
    )
    return success(
        {"id": request.state.request_id, "text_length": len(data.text), **prediction},
        "Analyse réalisée",
    )


@router.get("/info", summary="Description du modèle, de son état et de ses limites")
def model_info(analyzer: SentimentAnalyzer | None = Depends(get_analyzer)):
    settings = get_settings()
    return success(
        {
            "task": "sentiment-analysis",
            "model": settings.AI_MODEL_NAME,
            "status": analyzer.status.value if analyzer else ModelStatus.NOT_LOADED.value,
            "labels": LABELS_FR,
            "confidence_threshold": settings.AI_CONFIDENCE_THRESHOLD,
            "max_text_length": settings.AI_MAX_TEXT_LENGTH,
            "languages": "multilingue (fr, en, ar, es, de, ...)",
            "limitations": LIMITATIONS,
        },
        "Informations du modèle",
    )
