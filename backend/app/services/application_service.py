"""Gestion des applications clientes et contrôle de propriété (anti accès horizontal)."""
import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.permissions import Permission, has_permission
from app.core.plans import MAX_APPS_PER_USER, PLAN_LIMITS
from app.core.responses import AppError
from app.models import Application, Plan, Quota, User
from repositories.application_repository import ApplicationRepository
from schemas.application import ApplicationCreate, ApplicationOut

logger = logging.getLogger("apisec.apps")

# 404 (et non 403) pour une ressource d'autrui : on ne révèle pas qu'elle existe
APP_NOT_FOUND = AppError(404, "APPLICATION_NOT_FOUND", "Application introuvable")


class ApplicationService:
    def __init__(self, db: Session):
        self.db = db
        self.apps = ApplicationRepository(db)

    def create(self, owner: User, data: ApplicationCreate) -> Application:
        if self.apps.count_for_owner(owner.id) >= MAX_APPS_PER_USER:
            raise AppError(
                409, "APP_LIMIT_REACHED", f"Limite de {MAX_APPS_PER_USER} applications atteinte"
            )
        if self.apps.name_exists(owner.id, data.name):
            raise AppError(409, "APP_NAME_EXISTS", "Vous avez déjà une application avec ce nom")

        limits = PLAN_LIMITS[Plan.FREE]
        app = Application(owner_id=owner.id, name=data.name, description=data.description)
        app.quota = Quota(
            per_minute=limits.per_minute, per_hour=limits.per_hour, per_day=limits.per_day
        )
        try:
            self.apps.add(app)
            self.db.commit()
        except IntegrityError:  # deux créations simultanées avec le même nom
            self.db.rollback()
            raise AppError(409, "APP_NAME_EXISTS", "Vous avez déjà une application avec ce nom")
        logger.info("Application créée app_id=%s owner_id=%s", app.id, owner.id)
        return app

    def get_accessible(self, user: User, app_id: int, *, admin_perm: Permission) -> Application:
        """Retourne l'application si l'utilisateur en est propriétaire,
        ou s'il détient la permission d'administration indiquée."""
        app = self.apps.get(app_id)
        if app is None:
            raise APP_NOT_FOUND
        if app.owner_id != user.id and not has_permission(user.role, admin_perm):
            raise APP_NOT_FOUND
        return app

    def delete(self, user: User, app_id: int, reason: str | None = None) -> None:
        """Supprime l'application, ses clés et son quota. Les journaux d'usage sont gardés
        (application_id passe à NULL) : les statistiques passées restent justes."""
        app = self.get_accessible(user, app_id, admin_perm=Permission.APP_MANAGE)
        if app.owner_id != user.id:  # suppression par un admin : tracée
            from app.services.admin_service import AdminService
            AdminService(self.db)._audit(user, "delete_app", app, reason=reason)
        self.db.delete(app)
        self.db.commit()
        logger.info("Application supprimée app_id=%s par user_id=%s", app_id, user.id)

    def get_owned(self, user: User, app_id: int) -> Application:
        """Strictement propriétaire (même l'admin ne crée pas de clé pour autrui)."""
        app = self.apps.get(app_id)
        if app is None or app.owner_id != user.id:
            raise APP_NOT_FOUND
        return app

    def list_for(self, user: User, scope_all: bool) -> list[Application]:
        if scope_all:
            if not has_permission(user.role, Permission.APP_READ_ALL):
                raise AppError(403, "FORBIDDEN", "Permission insuffisante")
            return self.apps.list_all()
        return self.apps.list_for_owner(user.id)

    def to_out(self, apps: list[Application]) -> list[dict]:
        counts = self.apps.active_key_counts([a.id for a in apps])
        return [
            ApplicationOut.model_validate(a)
            .model_copy(update={"active_keys": counts.get(a.id, 0)})
            .model_dump(mode="json")
            for a in apps
        ]
