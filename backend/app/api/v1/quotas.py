from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import require_permission
from app.core.database import get_db
from app.core.permissions import Permission
from app.core.responses import success
from app.models import User
from app.services.admin_service import AdminService
from app.services.application_service import ApplicationService
from schemas.admin import QuotaUpdate

router = APIRouter(prefix="/quotas", tags=["Quotas"])


@router.put("/{app_id}", summary="Modifier le quota d'une application (admin)")
def update_quota(
    app_id: int,
    data: QuotaUpdate,
    admin: User = Depends(require_permission(Permission.QUOTA_UPDATE)),
    db: Session = Depends(get_db),
):
    app = AdminService(db).update_quota(admin, app_id, data)
    return success(ApplicationService(db).to_out([app])[0], "Quota mis à jour")
