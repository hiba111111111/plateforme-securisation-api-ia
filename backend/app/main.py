"""Point d'entrée FastAPI.

Lancement (depuis le dossier backend/) :
    uvicorn app.main:app --reload
Documentation interactive : http://localhost:8000/docs
"""
import logging
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ai.sentiment import TransformersSentimentAnalyzer
from app.api.v1.router import api_router
from app.core import database
from app.core.config import get_settings
from app.core.responses import register_exception_handlers, success
from app.middleware.gateway import GatewayMiddleware
from app.core.timeutils import utcnow
from app.services.bootstrap import ensure_admin
from repositories.usage_repository import UsageRepository

settings = get_settings()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    database.init_db()
    with database.SessionLocal() as db:
        ensure_admin(db)
        # Politique de conservation : les journaux plus anciens sont supprimés
        cutoff = utcnow() - timedelta(days=settings.USAGE_LOG_RETENTION_DAYS)
        purged = UsageRepository(db).purge_before(cutoff)
        if purged:
            logging.getLogger("apisec").info("%s journaux d'usage purgés (rétention)", purged)

    app.state.analyzer = None
    if settings.AI_ENABLED:
        analyzer = TransformersSentimentAnalyzer(settings.AI_MODEL_NAME)
        analyzer.load_in_background()  # l'API démarre sans attendre le modèle
        app.state.analyzer = analyzer
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description=(
        "Plateforme de gestion et de sécurisation des APIs intelligentes : "
        "comptes, rôles, clés API, JWT, quotas, journalisation et supervision.\n\n"
        "**Portail** : authentification par JWT (`Authorization: Bearer ...`).\n\n"
        "**Services IA** : authentification par clé API (`X-API-Key: sk_...`) et quotas."
    ),
    lifespan=lifespan,
    # Swagger public uniquement hors production ; sinon via /api/v1/docs/openapi (docs:read)
    docs_url=None if settings.ENVIRONMENT == "production" else "/docs",
    redoc_url=None,
    openapi_url=None if settings.ENVIRONMENT == "production" else "/openapi.json",
)

# Ordre : le dernier ajouté est le plus externe. CORS enveloppe la passerelle.
app.add_middleware(GatewayMiddleware, api_prefix=settings.API_V1_PREFIX)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key"],
    expose_headers=[
        "X-Request-ID", "X-Response-Time", "Server-Timing", "Retry-After",
        "X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset", "X-RateLimit-Window",
    ],
)

register_exception_handlers(app)
app.include_router(api_router, prefix=settings.API_V1_PREFIX)


@app.get("/", include_in_schema=False)
@app.get(settings.API_V1_PREFIX, include_in_schema=False)
def index():
    """Page d'accueil : indique où aller au lieu d'un 404 à la racine."""
    links = {
        "health": f"{settings.API_V1_PREFIX}/health",
        "ai_info": f"{settings.API_V1_PREFIX}/ai/info",
    }
    if app.docs_url:  # Swagger seulement hors production
        links["docs"] = app.docs_url
    return success({"name": settings.APP_NAME, "version": app.version, "links": links},
                   "API opérationnelle")
