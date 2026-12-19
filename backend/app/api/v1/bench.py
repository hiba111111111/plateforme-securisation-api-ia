"""Routes de mesure de performance — ACTIVÉES UNIQUEMENT si BENCHMARK_MODE=true.

But (fiche, section 6) : mesurer l'impact du contrôle d'accès et du quota sur le
temps de réponse. Chaque paire de routes exécute exactement le même code, à la
seule différence de la dépendance require_api_key (authentification + quota) :

    GET  /bench/ping              ↔  GET  /bench/ping-protected
    POST /bench/sentiment         ↔  POST /ai/sentiment

Ne jamais activer en production : /bench/sentiment expose le modèle sans contrôle.
"""
from fastapi import APIRouter, Depends, Request

from ai.sentiment import SentimentAnalyzer
from app.api.gateway import require_api_key
from app.api.v1.ai import get_analyzer, run_sentiment
from app.core.responses import success
from app.models import ApiKey
from schemas.ai import SentimentRequest

router = APIRouter(prefix="/bench", tags=["Benchmark (BENCHMARK_MODE)"])


@router.get("/ping", summary="Référence sans contrôle d'accès")
def ping():
    return success({"pong": True}, "pong")


@router.get("/ping-protected", summary="Même réponse, derrière clé API + quota")
def ping_protected(_key: ApiKey = Depends(require_api_key)):
    return success({"pong": True}, "pong")


@router.post("/sentiment", summary="Inférence IA sans contrôle d'accès (référence)")
def sentiment_unprotected(
    data: SentimentRequest,
    request: Request,
    analyzer: SentimentAnalyzer | None = Depends(get_analyzer),
):
    return run_sentiment(data, request, analyzer)
