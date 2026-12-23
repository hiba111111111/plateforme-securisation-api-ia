from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import require_permission
from app.core.database import get_db
from app.core.permissions import Permission
from app.core.responses import success
from app.models import User
from app.services.application_service import ApplicationService
from schemas.application import ApplicationCreate

router = APIRouter(prefix="/apps", tags=["Applications"])


@router.post("", status_code=201, summary="Créer une application cliente")
def create_app(
    data: ApplicationCreate,
    user: User = Depends(require_permission(Permission.APP_CREATE)),
    db: Session = Depends(get_db),
):
    service = ApplicationService(db)
    app = service.create(user, data)
    return success(service.to_out([app])[0], "Application créée", status_code=201)


@router.get("", summary="Lister mes applications (scope=all pour l'admin)")
def list_apps(
    scope: str = Query("mine", pattern="^(mine|all)$"),
    user: User = Depends(require_permission(Permission.APP_READ_OWN)),
    db: Session = Depends(get_db),
):
    service = ApplicationService(db)
    apps = service.list_for(user, scope_all=(scope == "all"))
    return success(service.to_out(apps), f"{len(apps)} application(s)")


@router.delete("/{app_id}", status_code=204,
               summary="Supprimer une application (propriétaire, ou admin avec motif tracé)")
def delete_app(
    app_id: int,
    reason: str | None = Query(None, max_length=255),
    user: User = Depends(require_permission(Permission.APP_CREATE)),
    db: Session = Depends(get_db),
):
    ApplicationService(db).delete(user, app_id, reason)
    return Response(status_code=204)


@router.get("/{app_id}", summary="Détail d'une application")
def get_app(
    app_id: int,
    user: User = Depends(require_permission(Permission.APP_READ_OWN)),
    db: Session = Depends(get_db),
):
    service = ApplicationService(db)
    app = service.get_accessible(user, app_id, admin_perm=Permission.APP_READ_ALL)
    return success(service.to_out([app])[0], "Application")
