"""Middleware de passerelle, appliqué à toutes les routes /api/... :

1. Identifiant de requête (X-Request-ID) + chronométrage
2. Limite de taille du corps (413)
3. Limitation par IP des routes d'authentification (429)
4. En-têtes de sécurité + en-têtes de quota (X-RateLimit-*) + Server-Timing
5. Journalisation de l'appel dans usage_logs — SANS aucun secret :
   ni corps, ni query string, ni en-têtes Authorization / X-API-Key.
"""
import hmac
import ipaddress
import logging
import time
import uuid

from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core import database
from app.core.config import get_settings
from app.core.rate_limiter import auth_ip_limiter
from app.models import UsageLog

logger = logging.getLogger("apisec.gateway")

AUTH_LIMITED_PATHS = {"/auth/login", "/auth/register", "/auth/refresh", "/auth/password"}

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


def _error(status: int, code: str, message: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"success": False, "error": {"code": code, "message": message, "details": []}},
        headers=headers,
    )


def _endpoint_template(request: Request) -> str:
    """/api/v1/keys/{key_id} plutôt que /api/v1/keys/42 : agrégation propre des statistiques."""
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return path or request.url.path


def resolve_client_ip(request: Request, settings) -> str | None:
    """IP du client. X-Forwarded-For n'est cru QUE s'il vient du portail (secret partagé) :
    sinon n'importe qui pourrait choisir son IP et contourner la limite par adresse."""
    peer = request.client.host if request.client else None
    secret = settings.PORTAL_PROXY_SECRET
    given = request.headers.get("x-portal-secret")
    forwarded = request.headers.get("x-forwarded-for")
    if secret and given and forwarded and hmac.compare_digest(given.encode(), secret.encode()):
        candidate = forwarded.split(",")[0].strip()
        try:
            return str(ipaddress.ip_address(candidate))
        except ValueError:
            logger.warning("X-Forwarded-For invalide ignoré")
    return peer


def _write_usage_log(entry: dict) -> None:
    try:
        with database.SessionLocal() as db:
            db.add(UsageLog(**entry))
            db.commit()
    except Exception:  # la journalisation ne doit jamais faire échouer l'appel
        logger.exception("Échec d'écriture du journal d'usage")


class GatewayMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, api_prefix: str = "/api"):
        super().__init__(app)
        self.api_prefix = api_prefix

    async def dispatch(self, request: Request, call_next) -> Response:
        if not request.url.path.startswith(self.api_prefix):
            return await call_next(request)  # /docs, /openapi.json : non journalisés

        settings = get_settings()
        start = time.perf_counter()
        state = request.state
        state.request_id = str(uuid.uuid4())
        client_ip = resolve_client_ip(request, settings)
        state.client_ip = client_ip  # utilisé aussi par la connexion (blocage par e-mail + IP)

        response = await self._guarded_call(request, call_next, settings, client_ip)

        duration_ms = (time.perf_counter() - start) * 1000
        self._decorate(response, state, duration_ms, settings)

        if request.url.path == f"{self.api_prefix}/health":
            return response  # sonde technique : ne doit pas fausser les statistiques

        await run_in_threadpool(
            _write_usage_log,
            {
                "request_id": state.request_id,
                "user_id": getattr(state, "user_id", None),
                "application_id": getattr(state, "application_id", None),
                "key_prefix": getattr(state, "key_prefix", None),
                "auth_method": getattr(state, "auth_method", None),
                "method": request.method,
                "endpoint": _endpoint_template(request)[:255],
                "status_code": response.status_code,
                "duration_ms": round(duration_ms, 3),
                "gateway_ms": getattr(state, "gateway_ms", None),
                "inference_ms": getattr(state, "inference_ms", None),
                "client_ip": client_ip,
                "error_code": getattr(state, "error_code", None),
            },
        )
        return response

    async def _guarded_call(self, request: Request, call_next, settings, client_ip) -> Response:
        state = request.state

        # --- Taille maximale du corps ---
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > settings.MAX_BODY_BYTES:
            state.error_code = "PAYLOAD_TOO_LARGE"
            return _error(413, "PAYLOAD_TOO_LARGE", "Corps de requête trop volumineux")

        if not length and request.headers.get("transfer-encoding"):
            state.error_code = "LENGTH_REQUIRED"  # corps « chunked » : taille inconnue
            return _error(411, "LENGTH_REQUIRED", "En-tête Content-Length requis")

        # --- Limitation par IP sur l'authentification ---
        sub_path = request.url.path.removeprefix(settings.API_V1_PREFIX)
        if request.method in ("POST", "PUT") and sub_path in AUTH_LIMITED_PATHS:
            result = auth_ip_limiter.hit(
                f"ip:{client_ip}:{sub_path}", {"minute": settings.AUTH_RATE_LIMIT_PER_MINUTE}
            )
            if not result.allowed:
                state.error_code = "TOO_MANY_REQUESTS"
                logger.warning("Limite IP atteinte sur %s", sub_path)
                return _error(
                    429, "TOO_MANY_REQUESTS",
                    "Trop de requêtes depuis cette adresse. Réessayez plus tard.",
                    headers=result.headers(),
                )

        try:
            return await call_next(request)
        except Exception:
            state.error_code = "INTERNAL_ERROR"
            logger.exception("Erreur non gérée")
            return _error(500, "INTERNAL_ERROR", "Erreur interne du serveur")

    @staticmethod
    def _decorate(response: Response, state, duration_ms: float, settings) -> None:
        response.headers["X-Request-ID"] = state.request_id
        response.headers["X-Response-Time"] = f"{duration_ms:.2f}ms"
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        if settings.ENVIRONMENT == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        for k, v in (getattr(state, "rate_limit_headers", None) or {}).items():
            response.headers.setdefault(k, v)

        # Server-Timing : rend visible le coût de la passerelle vs l'inférence IA
        timings = [f"total;dur={duration_ms:.2f}"]
        if getattr(state, "gateway_ms", None) is not None:
            timings.append(f"gateway;dur={state.gateway_ms:.2f}")
        if getattr(state, "queue_ms", None) is not None:
            timings.append(f"queue;dur={state.queue_ms:.2f}")
        if getattr(state, "inference_ms", None) is not None:
            timings.append(f"inference;dur={state.inference_ms:.2f}")
        response.headers["Server-Timing"] = ", ".join(timings)
