"""Création idempotente du compte administrateur initial depuis le .env."""
import logging

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.permissions import Role
from app.core.security import hash_password
from app.models import User
from repositories.user_repository import UserRepository

logger = logging.getLogger("apisec.bootstrap")


def ensure_admin(db: Session) -> User | None:
    settings = get_settings()
    if not settings.ADMIN_EMAIL or not settings.ADMIN_PASSWORD:
        return None
    repo = UserRepository(db)
    existing = repo.get_by_email(settings.ADMIN_EMAIL)
    if existing:
        if existing.role != Role.ADMIN:
            # On ne promeut JAMAIS automatiquement un compte ordinaire : quelqu'un a pu
            # s'inscrire avec cette adresse avant le premier démarrage.
            raise RuntimeError(
                "ADMIN_EMAIL correspond à un compte non administrateur : aucun admin n'a été créé. "
                "Changez ADMIN_EMAIL dans .env ou corrigez ce compte."
            )
        return existing
    admin = User(
        email=settings.ADMIN_EMAIL.strip().lower(),
        full_name="Administrateur sécurité",
        password_hash=hash_password(settings.ADMIN_PASSWORD),
        role=Role.ADMIN,
    )
    repo.add(admin)
    db.commit()
    logger.info("Compte administrateur initial créé (user_id=%s)", admin.id)
    return admin
