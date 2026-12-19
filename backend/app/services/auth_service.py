"""Logique d'authentification : inscription, connexion, renouvellement, déconnexion."""
import logging
from datetime import timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.responses import AppError
from app.core.security import (
    create_access_token,
    generate_opaque_token,
    hash_password,
    hash_secret,
    password_needs_rehash,
    verify_password,
)
from app.core.timeutils import as_aware, utcnow
from app.models import RefreshToken, User
from repositories.refresh_token_repository import RefreshTokenRepository
from repositories.user_repository import UserRepository
from schemas.auth import LoginRequest, RegisterRequest, TokenPair

settings = get_settings()
logger = logging.getLogger("apisec.auth")

# Message volontairement identique pour « e-mail inconnu » et « mauvais mot de passe »
# afin de ne pas révéler quels comptes existent (énumération).
_INVALID_CREDENTIALS = AppError(401, "INVALID_CREDENTIALS", "E-mail ou mot de passe incorrect")
_INVALID_REFRESH = AppError(401, "INVALID_REFRESH_TOKEN", "Jeton de renouvellement invalide ou expiré")


class AuthService:
    def __init__(self, db: Session):
        self.db = db
        self.users = UserRepository(db)
        self.tokens = RefreshTokenRepository(db)

    # ---------- Inscription ----------
    def register(self, data: RegisterRequest) -> User:
        if self.users.get_by_email(data.email):
            raise AppError(409, "EMAIL_ALREADY_EXISTS", "Un compte existe déjà avec cet e-mail")
        user = User(
            email=data.email,
            full_name=data.full_name,
            password_hash=hash_password(data.password),
            role=data.role,
        )
        try:
            self.users.add(user)
            self.db.commit()
        except IntegrityError:  # course entre deux inscriptions simultanées
            self.db.rollback()
            raise AppError(409, "EMAIL_ALREADY_EXISTS", "Un compte existe déjà avec cet e-mail")
        logger.info("Inscription user_id=%s role=%s", user.id, user.role)
        return user

    # ---------- Connexion ----------
    def login(self, data: LoginRequest) -> tuple[User, TokenPair]:
        user = self.users.get_by_email(data.email)
        now = utcnow()

        if user and as_aware(user.locked_until) and as_aware(user.locked_until) > now:
            retry_after = int((as_aware(user.locked_until) - now).total_seconds()) + 1
            raise AppError(
                429,
                "ACCOUNT_LOCKED",
                "Trop de tentatives échouées. Réessayez plus tard.",
                headers={"Retry-After": str(retry_after)},
            )

        # verify_password s'exécute même si l'utilisateur n'existe pas (temps constant)
        if not verify_password(data.password, user.password_hash if user else None):
            if user:
                self._register_failed_attempt(user)
            raise _INVALID_CREDENTIALS

        if not user.is_active:
            raise AppError(403, "ACCOUNT_DISABLED", "Ce compte est désactivé")

        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login_at = now
        if password_needs_rehash(user.password_hash):
            user.password_hash = hash_password(data.password)

        pair = self._issue_tokens(user)
        self.db.commit()
        logger.info("Connexion réussie user_id=%s", user.id)
        return user, pair

    def _register_failed_attempt(self, user: User) -> None:
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= settings.MAX_LOGIN_ATTEMPTS:
            user.locked_until = utcnow() + timedelta(minutes=settings.LOCKOUT_MINUTES)
            user.failed_login_attempts = 0
            logger.warning("Compte verrouillé (force brute) user_id=%s", user.id)
        self.db.commit()

    # ---------- Renouvellement (rotation) ----------
    def refresh(self, raw_token: str) -> TokenPair:
        stored = self.tokens.get_by_hash(hash_secret(raw_token))
        if stored is None:
            raise _INVALID_REFRESH

        if stored.revoked_at is not None:
            # Réutilisation d'un jeton déjà consommé : signe de vol probable.
            # On révoque toute la « famille » de jetons de l'utilisateur.
            self.tokens.revoke_all_for_user(stored.user_id)
            self.db.commit()
            logger.warning("Réutilisation de refresh token détectée user_id=%s", stored.user_id)
            raise _INVALID_REFRESH

        if as_aware(stored.expires_at) <= utcnow():
            raise _INVALID_REFRESH

        user = self.users.get(stored.user_id)
        if user is None or not user.is_active:
            raise AppError(403, "ACCOUNT_DISABLED", "Ce compte est désactivé")

        stored.revoked_at = utcnow()  # rotation : l'ancien jeton devient inutilisable
        pair = self._issue_tokens(user)
        self.db.commit()
        return pair

    # ---------- Déconnexion ----------
    def logout(self, raw_token: str, user: User) -> None:
        stored = self.tokens.get_by_hash(hash_secret(raw_token))
        # On n'indique pas si le jeton existait : la déconnexion est idempotente
        if stored and stored.user_id == user.id and stored.revoked_at is None:
            stored.revoked_at = utcnow()
            self.db.commit()

    # ---------- Interne ----------
    def _issue_tokens(self, user: User) -> TokenPair:
        access, expires_in = create_access_token(
            user.id, user.role.value, version=user.token_version or 0
        )
        raw_refresh = generate_opaque_token()
        self.tokens.add(
            RefreshToken(
                user_id=user.id,
                token_hash=hash_secret(raw_refresh),
                expires_at=utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
            )
        )
        return TokenPair(access_token=access, refresh_token=raw_refresh, expires_in=expires_in)
