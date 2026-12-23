"""Primitives cryptographiques : mots de passe, JWT, empreintes de jetons/clés.

- Mots de passe : Argon2id (lent par conception, résiste au brute-force hors ligne).
- Jetons opaques et clés API : HMAC-SHA256 avec un « pepper » secret. Ce sont des
  valeurs aléatoires à haute entropie : un hachage rapide suffit, et le pepper
  rend une fuite de la base inexploitable sans le secret serveur.
- JWT d'accès : HS256, courte durée, claims obligatoires vérifiés.
"""
import hashlib
import hmac
import secrets
import uuid
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import get_settings
from app.core.timeutils import utcnow

settings = get_settings()

_ph = PasswordHasher()  # Argon2id, paramètres recommandés par la RFC 9106
# Hash factice : permet d'effectuer une vérification même si l'e-mail n'existe pas,
# afin que le temps de réponse ne révèle pas quels comptes existent.
_DUMMY_HASH = _ph.hash(secrets.token_urlsafe(16))

JWT_ISSUER = "apisec-platform"
ACCESS_TOKEN_TYPE = "access"


# ---------- Mots de passe ----------

def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _ph.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _ph.check_needs_rehash(password_hash)


# ---------- Empreintes de secrets aléatoires (refresh tokens, clés API) ----------

def hash_secret(value: str) -> str:
    return hmac.new(
        settings.API_KEY_PEPPER.encode(), value.encode(), hashlib.sha256
    ).hexdigest()


def secrets_match(value: str, expected_hash: str) -> bool:
    return hmac.compare_digest(hash_secret(value), expected_hash)


def generate_opaque_token() -> str:
    return secrets.token_urlsafe(48)


def generate_temporary_password(length: int = 16) -> str:
    """Mot de passe temporaire conforme à la politique (minuscule, majuscule, chiffre)."""
    import string
    alphabet = string.ascii_letters + string.digits
    while True:
        pwd = "".join(secrets.choice(alphabet) for _ in range(length))
        if any(c.islower() for c in pwd) and any(c.isupper() for c in pwd) and any(
                c.isdigit() for c in pwd):
            return pwd


# ---------- JWT ----------

class TokenError(Exception):
    """Jeton absent, invalide, expiré ou d'un mauvais type."""


def create_access_token(
    user_id: int, role: str, expires_delta: timedelta | None = None, version: int = 0
) -> tuple[str, int]:
    """Retourne (jeton, durée de validité en secondes)."""
    delta = expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    now = utcnow()
    payload = {
        "sub": str(user_id),
        "role": role,
        "ver": version,
        "type": ACCESS_TOKEN_TYPE,
        "iss": JWT_ISSUER,
        "iat": now,
        "exp": now + delta,
        "jti": str(uuid.uuid4()),
    }
    token = jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return token, int(delta.total_seconds())


def decode_access_token(token: str) -> dict:
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],  # liste blanche : bloque "alg": "none"
            issuer=JWT_ISSUER,
            options={"require": ["sub", "exp", "iat", "iss", "type"]},
        )
    except jwt.ExpiredSignatureError as e:
        raise TokenError("Jeton expiré") from e
    except jwt.PyJWTError as e:
        raise TokenError("Jeton invalide") from e
    if payload.get("type") != ACCESS_TOKEN_TYPE:
        raise TokenError("Type de jeton invalide")
    return payload
