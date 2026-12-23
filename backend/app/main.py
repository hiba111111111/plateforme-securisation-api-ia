"""Point d'entrée FastAPI.

Lancement (depuis le dossier backend/) :
    uvicorn app.main:app --reload
Documentation interactive : http://localhost:8000/docs
"""
import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from ai.sentiment import TransformersSentimentAnalyzer
from app.api.v1.router import api_router
from app.core import database
from app.core.config import get_settings
from app.core.responses import register_exception_handlers, success
from app.middleware.gateway import GatewayMiddleware
from app.core.timeutils import utcnow
from app.services.bootstrap import ensure_admin
from repositories.login_failure_repository import LoginFailureRepository
from repositories.usage_repository import UsageRepository

settings = get_settings()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")


PURGE_INTERVAL_S = 24 * 3600


def purge_old_logs() -> int:
    """Politique de conservation : supprime les journaux plus anciens que la rétention."""
    with database.SessionLocal() as db:
        cutoff = utcnow() - timedelta(days=settings.USAGE_LOG_RETENTION_DAYS)
        purged = UsageRepository(db).purge_before(cutoff)
        # Compteurs d'échecs de connexion inactifs depuis 1 jour (verrou terminé)
        LoginFailureRepository(db).purge_before(utcnow() - timedelta(days=1))
    if purged:
        logging.getLogger("apisec").info("%s journaux d'usage purgés (rétention)", purged)
    return purged


async def _purge_daily() -> None:
    # Un serveur qui reste allumé doit aussi respecter la rétention (pas seulement au démarrage)
    while True:
        await asyncio.sleep(PURGE_INTERVAL_S)
        try:
            await run_in_threadpool(purge_old_logs)
        except Exception:  # pragma: no cover - ne doit jamais arrêter le serveur
            logging.getLogger("apisec").exception("Échec de la purge des journaux")


def restore_quota_counters() -> int:
    """Quotas en mémoire : après un redémarrage, on recompte les appels du jour en cours
    depuis usage_logs pour que le client ne retrouve pas un quota neuf."""
    from collections import defaultdict

    from app.core.rate_limiter import quota_limiter
    from app.core.timeutils import as_aware

    with database.SessionLocal() as db:
        rows = UsageRepository(db).quota_consuming_calls_since(utcnow() - timedelta(days=1))
    per_app: dict[int, list[float]] = defaultdict(list)
    for app_id, ts in rows:
        per_app[app_id].append(as_aware(ts).timestamp())
    for app_id, stamps in per_app.items():
        quota_limiter.restore(f"app:{app_id}", stamps)
    return len(rows)


@asynccontextmanager
async def lifespan(app: FastAPI):
    database.init_db()
    with database.SessionLocal() as db:
        ensure_admin(db)
    purge_old_logs()
    restored = restore_quota_counters()
    if restored:
        logging.getLogger("apisec").info("Quotas restaurés : %s appel(s) du jour recomptés", restored)
    purge_task = asyncio.create_task(_purge_daily())

    app.state.analyzer = None
    if settings.AI_ENABLED:
        analyzer = TransformersSentimentAnalyzer(settings.AI_MODEL_NAME)
        analyzer.load_in_background()  # l'API démarre sans attendre le modèle
        app.state.analyzer = analyzer
    yield
    purge_task.cancel()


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
