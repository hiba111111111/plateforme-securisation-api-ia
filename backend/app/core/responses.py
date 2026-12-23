"""Format JSON unifié (Annexe A.2) et gestion centralisée des erreurs."""
import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException  # couvre aussi les 404/405 du routeur

logger = logging.getLogger("apisec")


NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def success(
    data: Any = None,
    message: str = "OK",
    status_code: int = 200,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"success": True, "data": data, "message": message},
        headers=headers,
    )


def _error_body(code: str, message: str, details: list | None = None) -> dict:
    return {"success": False, "error": {"code": code, "message": message, "details": details or []}}


class AppError(Exception):
    """Erreur métier explicite, convertie en réponse JSON normalisée."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: list | None = None,
        headers: dict[str, str] | None = None,
    ):
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or []
        self.headers = headers


# Codes d'erreur par statut HTTP (pour les HTTPException génériques)
_DEFAULT_CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMIT_EXCEEDED",
    503: "SERVICE_UNAVAILABLE",
}


_MESSAGES_FR = {
    "missing": "Champ obligatoire",
    "extra_forbidden": "Champ non autorisé",
    "string_too_short": "Au moins {min_length} caractère(s)",
    "string_too_long": "Au plus {max_length} caractères",
    "string_pattern_mismatch": "Format ou caractères non autorisés",
    "string_type": "Texte attendu",
    "enum": "Valeur non autorisée",
    "int_parsing": "Nombre entier attendu",
    "int_type": "Nombre entier attendu",
    "bool_parsing": "Valeur vrai / faux attendue",
    "greater_than": "Doit être supérieur à {gt}",
    "greater_than_equal": "Doit être supérieur ou égal à {ge}",
    "less_than_equal": "Doit être inférieur ou égal à {le}",
}


def _message_fr(err: dict) -> str:
    if "email address" in err["msg"]:
        return "Adresse e-mail invalide"
    if err["type"] == "value_error":
        return err["msg"].removeprefix("Value error, ")
    template = _MESSAGES_FR.get(err["type"])
    return template.format(**err.get("ctx", {})) if template else "Valeur invalide"


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError):
        request.state.error_code = exc.code  # repris par la journalisation
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(exc.code, exc.message, exc.details),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError):
        if any(e["type"] == "json_invalid" for e in exc.errors()):  # Annexe A.3
            request.state.error_code = "BAD_REQUEST"
            return JSONResponse(status_code=400, content=_error_body("BAD_REQUEST", "JSON mal formé"))
        request.state.error_code = "VALIDATION_ERROR"
        # On ne renvoie jamais la valeur saisie ("input") : elle peut contenir un mot de passe
        details = [
            {"field": ".".join(str(p) for p in err["loc"] if p != "body"), "issue": _message_fr(err)}
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content=_error_body("VALIDATION_ERROR", "Données invalides", details),
        )

    @app.exception_handler(OverflowError)
    async def _overflow(request: Request, _: OverflowError):
        # Entier trop grand pour la base (ex. /apps/10^30) : erreur du client, pas du serveur
        request.state.error_code = "VALIDATION_ERROR"
        return JSONResponse(status_code=422, content=_error_body("VALIDATION_ERROR", "Nombre trop grand"))

    @app.exception_handler(HTTPException)
    async def _http_error(request: Request, exc: HTTPException):
        code = _DEFAULT_CODES.get(exc.status_code, "HTTP_ERROR")
        request.state.error_code = code
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(code, str(exc.detail)),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):
        logger.exception("Erreur interne non gérée: %s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content=_error_body("INTERNAL_ERROR", "Erreur interne du serveur"),
        )
