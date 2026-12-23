"""Actions de l'administrateur sécurité. Chaque action est tracée dans le journal d'audit."""
import logging
from dataclasses import asdict

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.plans import PLAN_LIMITS
from app.core.responses import AppError
from app.core.timeutils import utcnow
from app.core.security import generate_temporary_password, hash_password
from app.models import ApiKey, Application, AuditLog, KeyStatus, Quota, UsageLog, User
from repositories.login_failure_repository import LoginFailureRepository
from repositories.refresh_token_repository import RefreshTokenRepository
from schemas.admin import PlanUpdate, QuotaUpdate, RoleUpdate, StatusUpdate, UserCreate, UserUpdate

audit = logging.getLogger("apisec.audit")

USER_NOT_FOUND = AppError(404, "USER_NOT_FOUND", "Utilisateur introuvable")
APP_NOT_FOUND = AppError(404, "APPLICATION_NOT_FOUND", "Application introuvable")
SELF_FORBIDDEN = AppError(
    409, "CANNOT_MODIFY_SELF", "Un administrateur ne peut pas modifier son propre compte ainsi"
)
EMAIL_TAKEN = AppError(409, "EMAIL_ALREADY_EXISTS", "Un compte existe déjà avec cet e-mail")


class AdminService:
    def __init__(self, db: Session):
        self.db = db
        self.tokens = RefreshTokenRepository(db)

    # ---------- Utilisateurs ----------
    def _user(self, user_id: int) -> User:
        user = self.db.get(User, user_id)
        if user is None:
            raise USER_NOT_FOUND
        return user

    def list_users(self, page: int, page_size: int, search: str | None, role, is_active) -> dict:
        q = select(User)
        if search:
            term = search.strip().lower()  # autoescape : % et _ sont cherchés tels quels
            q = q.where(or_(
                func.lower(User.email).contains(term, autoescape=True),
                func.lower(User.full_name).contains(term, autoescape=True),
            ))
        if role is not None:
            q = q.where(User.role == role)
        if is_active is not None:
            q = q.where(User.is_active == is_active)
        total = self.db.scalar(select(func.count()).select_from(q.subquery()))
        users = self.db.scalars(q.order_by(User.id).offset((page - 1) * page_size).limit(page_size))
        return {"items": list(users), "total": total, "page": page, "page_size": page_size}

    def create_user(self, admin: User, data: UserCreate) -> tuple[User, str]:
        """Crée un compte avec un mot de passe temporaire, renvoyé UNE fois à l'admin
        (jamais stocké en clair ni journalisé). L'utilisateur le change dans « Mon compte »."""
        if self.db.scalar(select(User.id).where(User.email == data.email)) is not None:
            raise EMAIL_TAKEN
        temporary = generate_temporary_password()
        user = User(email=data.email, full_name=data.full_name, role=data.role,
                    password_hash=hash_password(temporary))
        self.db.add(user)
        try:
            self.db.flush()  # id nécessaire à la trace d'audit
        except IntegrityError:  # deux créations simultanées avec le même e-mail
            self.db.rollback()
            raise EMAIL_TAKEN
        self._audit(admin, "create_user", user, details=f"role={data.role}")
        self.db.commit()
        return user, temporary

    def update_user(self, admin: User, user_id: int, data: UserUpdate) -> User:
        """Modifie le nom et/ou l'e-mail. L'admin peut changer son propre nom, pas son
        e-mail : c'est l'identifiant du compte créé au démarrage (ADMIN_EMAIL)."""
        user = self._user(user_id)
        changes = []
        if data.email is not None and data.email != user.email:
            if user.id == admin.id:
                raise SELF_FORBIDDEN
            if self.db.scalar(select(User.id).where(User.email == data.email)) is not None:
                raise EMAIL_TAKEN
            LoginFailureRepository(self.db).clear(user.email.lower())
            changes.append(f"email: {user.email} -> {data.email}")
            user.email = data.email
        if data.full_name is not None and data.full_name != user.full_name:
            changes.append(f"nom: {user.full_name} -> {data.full_name}")
            user.full_name = data.full_name
        if not changes:
            return user  # rien à enregistrer ni à tracer
        try:
            self.db.flush()
        except IntegrityError:
            self.db.rollback()
            raise EMAIL_TAKEN
        self._audit(admin, "update_user", user, details="; ".join(changes))
        self.db.commit()
        return user

    def delete_user(self, admin: User, user_id: int, reason: str | None = None) -> None:
        """Supprime le compte, ses applications (clés et quotas compris) et ses sessions.
        Les journaux d'usage et d'audit sont gardés (identifiant passé à NULL)."""
        user = self._user(user_id)
        if user.id == admin.id:
            raise SELF_FORBIDDEN
        apps = len(user.applications)
        self._audit(admin, "delete_user", user, reason=reason,
                    details=f"role={user.role}, {apps} application(s) supprimée(s)")
        LoginFailureRepository(self.db).clear(user.email.lower())
        # Anonymise explicitement l'historique (en plus du ON DELETE SET NULL) :
        # le résultat ne dépend pas de l'activation des clés étrangères SQLite.
        app_ids = [a.id for a in user.applications]
        self.db.execute(update(UsageLog).where(UsageLog.user_id == user.id).values(user_id=None))
        if app_ids:
            self.db.execute(update(UsageLog).where(UsageLog.application_id.in_(app_ids))
                            .values(application_id=None))
        self.db.execute(update(AuditLog).where(AuditLog.admin_id == user.id).values(admin_id=None))
        self.db.delete(user)
        self.db.commit()

    # ---------- Journal d'audit ----------
    def _audit(self, admin: User, action: str, target, *, reason: str | None = None,
               details: str | None = None) -> None:
        """Ajoute la trace à la transaction en cours : l'action et sa trace sont
        enregistrées ensemble (commit) ou pas du tout."""
        is_user = isinstance(target, User)
        self.db.add(AuditLog(
            admin_id=admin.id, admin_email=admin.email, action=action,
            target_type="user" if is_user else "application", target_id=target.id,
            target_label=(target.email if is_user else target.name)[:255],
            reason=(reason or None) and reason[:255], details=details and details[:500],
        ))
        audit.info("admin_id=%s action=%s %s=%s", admin.id, action,
                   "target_user_id" if is_user else "app_id", target.id)

    def list_audit(self, page: int, page_size: int, action: str | None = None) -> dict:
        q = select(AuditLog)
        if action:
            q = q.where(AuditLog.action == action)
        total = self.db.scalar(select(func.count()).select_from(q.subquery()))
        rows = self.db.scalars(
            q.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size)
        )
        return {"items": list(rows), "total": total, "page": page, "page_size": page_size}

    def _revoke_sessions(self, user: User) -> None:
        """Invalide immédiatement les JWT (version) et tous les refresh tokens."""
        user.token_version = (user.token_version or 0) + 1
        self.tokens.revoke_all_for_user(user.id)

    def set_user_status(self, admin: User, user_id: int, data: StatusUpdate) -> User:
        user = self._user(user_id)
        if user.id == admin.id:
            raise SELF_FORBIDDEN
        user.is_active = data.is_active
        if not data.is_active:
            self._revoke_sessions(user)
        self._audit(admin, "activate_user" if data.is_active else "suspend_user", user,
                    reason=data.reason)
        self.db.commit()
        return user

    def set_user_role(self, admin: User, user_id: int, data: RoleUpdate) -> User:
        user = self._user(user_id)
        if user.id == admin.id:
            raise SELF_FORBIDDEN  # évite qu'un admin se retire ses propres droits par erreur
        old = user.role
        user.role = data.role
        self._revoke_sessions(user)  # les nouveaux droits s'appliquent à la prochaine connexion
        self._audit(admin, "change_role", user, details=f"{old} -> {data.role}")
        self.db.commit()
        return user

    def unlock_user(self, admin: User, user_id: int) -> User:
        user = self._user(user_id)
        user.failed_login_attempts = 0
        user.locked_until = None
        LoginFailureRepository(self.db).clear(user.email.lower())  # toutes les adresses
        self._audit(admin, "unlock_user", user)
        self.db.commit()
        return user

    def revoke_user_sessions(self, admin: User, user_id: int) -> User:
        user = self._user(user_id)
        self._revoke_sessions(user)
        self._audit(admin, "revoke_sessions", user)
        self.db.commit()
        return user

    def reset_password(self, admin: User, user_id: int, reason: str | None = None) -> str:
        """Mot de passe temporaire aléatoire, renvoyé UNE fois à l'admin, jamais stocké en
        clair ni journalisé. Sessions révoquées et verrous levés."""
        user = self._user(user_id)
        if user.id == admin.id:
            raise SELF_FORBIDDEN  # l'admin change le sien via PUT /auth/password
        temporary = generate_temporary_password()
        user.password_hash = hash_password(temporary)
        self._revoke_sessions(user)
        user.failed_login_attempts = 0
        user.locked_until = None
        LoginFailureRepository(self.db).clear(user.email.lower())
        self._audit(admin, "reset_password", user, reason=reason)
        self.db.commit()
        return temporary

    # ---------- Applications ----------
    def _app(self, app_id: int) -> Application:
        app = self.db.get(Application, app_id)
        if app is None:
            raise APP_NOT_FOUND
        return app

    def set_app_status(self, admin: User, app_id: int, data: StatusUpdate) -> Application:
        app = self._app(app_id)
        app.is_active = data.is_active
        self._audit(admin, "activate_app" if data.is_active else "suspend_app", app,
                    reason=data.reason)
        self.db.commit()
        return app

    def set_app_plan(self, admin: User, app_id: int, data: PlanUpdate) -> Application:
        app = self._app(app_id)
        app.plan = data.plan
        if data.apply_default_quota:
            self._apply_quota(app, asdict(PLAN_LIMITS[data.plan]))
        self._audit(admin, "change_plan", app, details=f"plan={data.plan}")
        self.db.commit()
        return app

    def update_quota(self, admin: User, app_id: int, data: QuotaUpdate) -> Application:
        app = self._app(app_id)
        self._apply_quota(app, data.model_dump())
        q = data.model_dump()
        self._audit(admin, "update_quota", app,
                    details=f"{q['per_minute']}/min, {q['per_hour']}/h, {q['per_day']}/jour")
        self.db.commit()
        return app

    @staticmethod
    def _apply_quota(app: Application, limits: dict) -> None:
        if app.quota is None:
            app.quota = Quota(**limits)
        else:
            for k, v in limits.items():
                setattr(app.quota, k, v)

    def revoke_all_app_keys(self, admin: User, app_id: int) -> int:
        app = self._app(app_id)
        now = utcnow()
        count = 0
        for key in app.api_keys:
            if key.status == KeyStatus.ACTIVE:
                key.status, key.revoked_at = KeyStatus.REVOKED, now
                count += 1
        self._audit(admin, "revoke_all_keys", app, details=f"{count} clé(s)")
        self.db.commit()
        return count

    # ---------- Vue d'ensemble ----------
    def overview(self) -> dict:
        now = utcnow()

        def count(model, *where):
            return self.db.scalar(select(func.count()).select_from(model).where(*where))

        def grouped(column, model):
            rows = self.db.execute(select(column, func.count()).select_from(model).group_by(column))
            return {str(getattr(k, "value", k)): v for k, v in rows}

        active_not_expired = (ApiKey.status == KeyStatus.ACTIVE) & (
            ApiKey.expires_at.is_(None) | (ApiKey.expires_at > now)
        )
        return {
            "users": {
                "total": count(User),
                "active": count(User, User.is_active.is_(True)),
                "suspended": count(User, User.is_active.is_(False)),
                "locked": count(User, User.locked_until > now),
                "by_role": grouped(User.role, User),
            },
            "applications": {
                "total": count(Application),
                "active": count(Application, Application.is_active.is_(True)),
                "suspended": count(Application, Application.is_active.is_(False)),
                "by_plan": grouped(Application.plan, Application),
            },
            "api_keys": {
                "active": count(ApiKey, active_not_expired),
                "revoked": count(ApiKey, ApiKey.status == KeyStatus.REVOKED),
                "expired": count(
                    ApiKey, ApiKey.status == KeyStatus.ACTIVE, ApiKey.expires_at <= now
                ),
            },
        }
