"""Cycle de vie des clés API : génération, listage, révocation, authentification.

Format d'une clé : sk_<8 hex>_<secret base64url 43 car.>
    ex. sk_3f9a1c2b_Vq0...   (≈ 256 bits d'entropie pour la partie secrète)
- « sk_3f9a1c2b » est le préfixe public : stocké en clair, sert à retrouver la clé
  et à l'identifier dans le portail et les journaux.
- La clé complète n'est JAMAIS stockée : seule son empreinte HMAC-SHA256 l'est.
- Elle est renvoyée une seule fois, dans la réponse de création.
"""
import logging
import re
import secrets
from datetime import timedelta

from sqlalchemy.orm import Session

from app.core.permissions import Permission, has_permission
from app.core.plans import MAX_ACTIVE_KEYS_PER_APP
from app.core.responses import AppError
from app.core.security import hash_secret, secrets_match
from app.core.timeutils import as_aware, utcnow
from app.models import ApiKey, KeyStatus, User
from app.services.application_service import ApplicationService
from repositories.api_key_repository import ApiKeyRepository
from schemas.api_key import ApiKeyCreate

logger = logging.getLogger("apisec.keys")

KEY_PATTERN = re.compile(r"^(sk_[0-9a-f]{8})_([A-Za-z0-9_\-]{43})$")
LAST_USED_RESOLUTION_S = 60
KEY_NOT_FOUND = AppError(404, "KEY_NOT_FOUND", "Clé introuvable")
INVALID_KEY = AppError(401, "INVALID_API_KEY", "Clé API invalide")


def _generate_raw_key() -> tuple[str, str]:
    prefix = f"sk_{secrets.token_hex(4)}"
    return prefix, f"{prefix}_{secrets.token_urlsafe(32)}"


class ApiKeyService:
    def __init__(self, db: Session):
        self.db = db
        self.keys = ApiKeyRepository(db)
        self.app_service = ApplicationService(db)
        # Clé dont l'empreinte a été vérifiée lors du dernier authenticate(),
        # même si elle est ensuite refusée (révoquée, expirée...) : sert à la traçabilité.
        self.identified_key: ApiKey | None = None

    # ---------- Création ----------
    def create(self, user: User, data: ApiKeyCreate) -> tuple[ApiKey, str]:
        app = self.app_service.get_owned(user, data.application_id)
        if not app.is_active:
            raise AppError(403, "APPLICATION_DISABLED", "Cette application est suspendue")
        if self.keys.count_active(app.id) >= MAX_ACTIVE_KEYS_PER_APP:
            raise AppError(
                409,
                "KEY_LIMIT_REACHED",
                f"Maximum {MAX_ACTIVE_KEYS_PER_APP} clés actives par application. "
                "Révoquez-en une avant d'en créer une nouvelle.",
            )

        for _ in range(5):  # collision de préfixe (2^32 possibilités) : on retente
            prefix, raw = _generate_raw_key()
            if not self.keys.prefix_exists(prefix):
                break
        else:  # pragma: no cover
            raise AppError(500, "INTERNAL_ERROR", "Impossible de générer une clé unique")

        key = ApiKey(
            application_id=app.id,
            name=data.name.strip(),
            prefix=prefix,
            key_hash=hash_secret(raw),
            expires_at=(
                utcnow() + timedelta(days=data.expires_in_days) if data.expires_in_days else None
            ),
        )
        self.keys.add(key)
        self.db.commit()
        logger.info("Clé créée prefix=%s app_id=%s", key.prefix, app.id)  # préfixe seulement
        return key, raw

    # ---------- Listage ----------
    def list_for(self, user: User, application_id: int | None) -> list[ApiKey]:
        if application_id is not None:
            self.app_service.get_owned(user, application_id)  # 404 si pas propriétaire
        return self.keys.list_for_owner(user.id, application_id)

    # ---------- Révocation ----------
    def revoke(self, user: User, key_id: int) -> ApiKey:
        key = self.keys.get(key_id)
        if key is None:
            raise KEY_NOT_FOUND
        is_owner = key.application.owner_id == user.id
        if not is_owner and not has_permission(user.role, Permission.KEY_REVOKE_ALL):
            raise KEY_NOT_FOUND  # pas de fuite d'information sur les clés d'autrui
        if key.status != KeyStatus.REVOKED:  # idempotent
            key.status = KeyStatus.REVOKED
            key.revoked_at = utcnow()
            self.db.commit()
            logger.info("Clé révoquée prefix=%s by_user_id=%s", key.prefix, user.id)
        return key

    # ---------- Authentification d'un appel (utilisé par la passerelle) ----------
    def authenticate(self, raw_key: str | None) -> ApiKey:
        """Valide une clé reçue dans X-API-Key. Lève AppError sinon.

        L'état (révoquée / expirée) n'est révélé qu'APRÈS vérification de l'empreinte :
        sans la clé complète, un attaquant n'apprend rien d'un préfixe.
        """
        if not raw_key:
            raise AppError(401, "API_KEY_MISSING", "En-tête X-API-Key requis")
        match = KEY_PATTERN.match(raw_key)
        if not match:
            raise INVALID_KEY
        key = self.keys.get_by_prefix(match.group(1))
        if key is None or not secrets_match(raw_key, key.key_hash):
            raise INVALID_KEY
        self.identified_key = key

        if key.status == KeyStatus.REVOKED:
            raise AppError(401, "API_KEY_REVOKED", "Cette clé a été révoquée")
        if key.expires_at and as_aware(key.expires_at) <= utcnow():
            raise AppError(401, "API_KEY_EXPIRED", "Cette clé a expiré")
        if not key.application.is_active:
            raise AppError(403, "APPLICATION_DISABLED", "Cette application est suspendue")
        if not key.application.owner.is_active:
            raise AppError(403, "ACCOUNT_DISABLED", "Le compte propriétaire est désactivé")

        # « Dernière utilisation » à la minute près : évite une écriture en base à
        # CHAQUE appel (contention SQLite mesurée par le test de charge).
        now = utcnow()
        last = as_aware(key.last_used_at)
        if last is None or (now - last).total_seconds() >= LAST_USED_RESOLUTION_S:
            key.last_used_at = now
            self.db.commit()
        return key
