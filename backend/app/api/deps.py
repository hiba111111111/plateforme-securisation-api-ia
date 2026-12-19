"""Dépendances FastAPI : utilisateur courant (JWT) et contrôle des permissions (RBAC)."""
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import Permission, has_permission
from app.core.responses import AppError
from app.core.security import TokenError, decode_access_token
from app.models import User

_bearer = HTTPBearer(auto_error=False, description="Jeton d'accès JWT")
_WWW = {"WWW-Authenticate": "Bearer"}


def get_current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    request.state.auth_method = "jwt"
    if creds is None or creds.scheme.lower() != "bearer":
        raise AppError(401, "UNAUTHORIZED", "Authentification requise", headers=_WWW)
    try:
        payload = decode_access_token(creds.credentials)
    except TokenError as e:
        code = "TOKEN_EXPIRED" if "expiré" in str(e) else "INVALID_TOKEN"
        raise AppError(401, code, str(e), headers=_WWW)

    user = db.get(User, int(payload["sub"])) if payload["sub"].isdigit() else None
    if user is None:
        raise AppError(401, "INVALID_TOKEN", "Jeton invalide", headers=_WWW)
    if payload.get("ver", 0) != (user.token_version or 0):
        raise AppError(401, "TOKEN_REVOKED", "Session révoquée, reconnectez-vous", headers=_WWW)
    request.state.user_id = user.id  # pour la journalisation
    # Vérifié à CHAQUE requête : une suspension est effective immédiatement,
    # même si le JWT n'a pas encore expiré.
    if not user.is_active:
        raise AppError(403, "ACCOUNT_DISABLED", "Ce compte est désactivé")
    return user


def require_permission(permission: Permission):
    """Usage : user = Depends(require_permission(Permission.QUOTA_UPDATE))"""

    def _checker(user: User = Depends(get_current_user)) -> User:
        if not has_permission(user.role, permission):
            raise AppError(403, "FORBIDDEN", "Permission insuffisante")
        return user

    return _checker
