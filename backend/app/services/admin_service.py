"""Actions de l'administrateur sécurité. Chaque action est tracée dans le journal d'audit."""
import logging
from dataclasses import asdict

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.plans import PLAN_LIMITS
from app.core.responses import AppError
from app.core.timeutils import utcnow
from app.core.security import generate_temporary_password, hash_password
from app.models import ApiKey, Application, AuditLog, KeyStatus, Quota, User
from repositories.login_failure_repository import LoginFailureRepository
from repositories.refresh_token_repository import RefreshTokenRepository
from schemas.admin import PlanUpdate, QuotaUpdate, RoleUpdate, StatusUpdate

audit = logging.getLogger("apisec.audit")

USER_NOT_FOUND = AppError(404, "USER_NOT_FOUND", "Utilisateur introuvable")
APP_NOT_FOUND = AppError(404, "APPLICATION_NOT_FOUND", "Application introuvable")
SELF_FORBIDDEN = AppError(
    409, "CANNOT_MODIFY_SELF", "Un administrateur ne peut pas modifier son propre compte ainsi"
)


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
