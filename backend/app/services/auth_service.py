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
from repositories.login_failure_repository import LoginFailureRepository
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
        self.failures = LoginFailureRepository(db)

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
    def login(self, data: LoginRequest, ip: str | None = None) -> tuple[User, TokenPair]:
        """Le compteur d'échecs est tenu par couple (e-mail, IP) : 5 échecs bloquent CETTE
        adresse pour CE compte pendant 15 min, sans bloquer le vrai propriétaire ailleurs."""
        email = data.email.strip().lower()
        ip = ip or "inconnue"
        user = self.users.get_by_email(data.email)
        now = utcnow()

        failure = self.failures.get(email, ip)
        locked = as_aware(failure.locked_until) if failure else None
        if locked and locked > now:
            retry_after = int((locked - now).total_seconds()) + 1
            raise AppError(
                429,
                "ACCOUNT_LOCKED",
                "Trop de tentatives échouées. Réessayez plus tard.",
                headers={"Retry-After": str(retry_after)},
            )

        # verify_password s'exécute même si l'utilisateur n'existe pas (temps constant)
        if not verify_password(data.password, user.password_hash if user else None):
            self._register_failed_attempt(email, ip, user)  # e-mail inconnu compris
            raise _INVALID_CREDENTIALS

        if not user.is_active:
            raise AppError(403, "ACCOUNT_DISABLED", "Ce compte est désactivé")

        self.failures.clear(email, ip)
        user.failed_login_attempts = 0
        user.locked_until = self.failures.latest_lock(email)  # verrous d'autres adresses
        user.last_login_at = now
        if password_needs_rehash(user.password_hash):
            user.password_hash = hash_password(data.password)

        pair = self._issue_tokens(user)
        self.db.commit()
        logger.info("Connexion réussie user_id=%s", user.id)
        return user, pair

    def _register_failed_attempt(self, email: str, ip: str, user: User | None) -> None:
        row = self.failures.get_or_create(email, ip)
        row.failures = (row.failures or 0) + 1
        row.updated_at = utcnow()
        if user is not None:
            user.failed_login_attempts = (user.failed_login_attempts or 0) + 1  # statistique
        if row.failures >= settings.MAX_LOGIN_ATTEMPTS:
            row.locked_until = utcnow() + timedelta(minutes=settings.LOCKOUT_MINUTES)
            row.failures = 0
            if user is not None:
                # Affichage admin : « verrouillé depuis au moins une adresse »
                user.locked_until = row.locked_until
                logger.warning("Verrouillage (force brute) user_id=%s pour une adresse", user.id)
        try:
            self.db.commit()
        except IntegrityError:  # deux échecs simultanés ont créé la même ligne
            self.db.rollback()

    # ---------- Mot de passe ----------
    def change_password(self, user: User, current: str, new: str) -> None:
        """Vérifie l'ancien mot de passe, puis révoque TOUTES les sessions (y compris
        celle-ci) : un voleur de session est déconnecté en même temps."""
        if not verify_password(current, user.password_hash):
            raise AppError(401, "INVALID_CREDENTIALS", "Mot de passe actuel incorrect")
        if verify_password(new, user.password_hash):
            raise AppError(422, "PASSWORD_UNCHANGED",
                           "Le nouveau mot de passe doit être différent de l'actuel")
        user.password_hash = hash_password(new)
        user.token_version = (user.token_version or 0) + 1
        self.tokens.revoke_all_for_user(user.id)
        self.db.commit()
        logger.info("Mot de passe changé user_id=%s (sessions révoquées)", user.id)

    # ---------- Renouvellement (rotation) ----------
    def refresh(self, raw_token: str) -> TokenPair:
        stored = self.tokens.get_by_hash(hash_secret(raw_token))
        if stored is None:
            raise _INVALID_REFRESH

        if stored.revoked_at is not None:
            # Réutilisation d'un jeton déjà consommé : signe de vol probable.
            # On révoque toute la « famille » de jetons de l'utilisateur.
            self.tokens.revoke_all_for_user(stored.user_id)
            owner = self.users.get(stored.user_id)
            if owner is not None:  # invalide aussi les JWT déjà émis
                owner.token_version = (owner.token_version or 0) + 1
            self.db.commit()
            logger.warning("Réutilisation de refresh token détectée user_id=%s", stored.user_id)
            raise _INVALID_REFRESH

        if as_aware(stored.expires_at) <= utcnow():
            raise _INVALID_REFRESH

        user = self.users.get(stored.user_id)
        if user is None or not user.is_active:
            raise AppError(403, "ACCOUNT_DISABLED", "Ce compte est désactivé")

        # Rotation : l'ancien jeton devient inutilisable. Révocation atomique : si une autre
        # requête vient de le consommer (course), celle-ci échoue sans émettre de jetons.
        if not self.tokens.consume(stored.id):
            self.db.rollback()
            raise _INVALID_REFRESH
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
