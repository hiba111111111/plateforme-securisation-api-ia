"""Administration sécurité : utilisateurs, rôles, suspensions, révocations, plans."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import require_permission
from app.core.database import get_db
from app.core.permissions import ROLE_PERMISSIONS, Permission, Role
from app.core.responses import success
from app.models import User
from app.services.admin_service import AdminService
from app.services.application_service import ApplicationService
from app.services.usage_service import UsageService
from schemas.admin import PlanUpdate, RoleUpdate, StatusUpdate
from schemas.auth import UserOut

router = APIRouter(prefix="/admin", tags=["Administration"])

_manage_users = require_permission(Permission.USER_MANAGE)
_manage_apps = require_permission(Permission.APP_MANAGE)


def _user_out(user: User) -> dict:
    data = UserOut.model_validate(user).model_dump(mode="json")
    data["locked_until"] = user.locked_until.isoformat() if user.locked_until else None
    data["failed_login_attempts"] = user.failed_login_attempts
    return data


# ---------------- Vue d'ensemble ----------------

@router.get("/stats", summary="Vue globale : utilisateurs, applications, clés, usage 24 h")
def admin_stats(
    admin: User = Depends(require_permission(Permission.USAGE_READ_ALL)),
    db: Session = Depends(get_db),
):
    usage = UsageService(db)
    apps, _ = usage.resolve_scope(admin, True, None)
    stats = usage.stats(apps, None, "day")
    return success(
        {**AdminService(db).overview(), "usage_24h": {
            k: stats[k] for k in ("totals", "latency_ms", "refusals_by_reason", "by_endpoint")
        }},
        "Vue d'ensemble",
    )


@router.get("/permissions", summary="Matrice rôles → permissions")
def permission_matrix(_: User = Depends(_manage_users)):
    return success(
        {role.value: sorted(p.value for p in perms) for role, perms in ROLE_PERMISSIONS.items()},
        "Matrice RBAC",
    )


# ---------------- Utilisateurs ----------------

@router.get("/users", summary="Lister / rechercher les utilisateurs")
def list_users(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    search: str | None = Query(None, max_length=100),
    role: Role | None = None,
    is_active: bool | None = None,
    _: User = Depends(_manage_users),
    db: Session = Depends(get_db),
):
    data = AdminService(db).list_users(page, page_size, search, role, is_active)
    data["items"] = [_user_out(u) for u in data["items"]]
    return success(data, f"{data['total']} utilisateur(s)")


@router.patch("/users/{user_id}/status", summary="Suspendre ou réactiver un compte")
def set_user_status(
    user_id: int, data: StatusUpdate,
    admin: User = Depends(_manage_users), db: Session = Depends(get_db),
):
    user = AdminService(db).set_user_status(admin, user_id, data)
    return success(_user_out(user), "Compte réactivé" if data.is_active else "Compte suspendu")


@router.patch("/users/{user_id}/role", summary="Changer le rôle d'un utilisateur")
def set_user_role(
    user_id: int, data: RoleUpdate,
    admin: User = Depends(_manage_users), db: Session = Depends(get_db),
):
    return success(_user_out(AdminService(db).set_user_role(admin, user_id, data)), "Rôle modifié")


@router.post("/users/{user_id}/unlock", summary="Déverrouiller un compte bloqué (force brute)")
def unlock_user(
    user_id: int, admin: User = Depends(_manage_users), db: Session = Depends(get_db),
):
    return success(_user_out(AdminService(db).unlock_user(admin, user_id)), "Compte déverrouillé")


@router.post("/users/{user_id}/revoke-sessions", summary="Révoquer immédiatement toutes les sessions")
def revoke_sessions(
    user_id: int, admin: User = Depends(_manage_users), db: Session = Depends(get_db),
):
    AdminService(db).revoke_user_sessions(admin, user_id)
    return success(None, "Sessions révoquées")


# ---------------- Applications ----------------

@router.patch("/apps/{app_id}/status", summary="Suspendre ou réactiver une application")
def set_app_status(
    app_id: int, data: StatusUpdate,
    admin: User = Depends(_manage_apps), db: Session = Depends(get_db),
):
    app = AdminService(db).set_app_status(admin, app_id, data)
    msg = "Application réactivée" if data.is_active else "Application suspendue"
    return success(ApplicationService(db).to_out([app])[0], msg)


@router.patch("/apps/{app_id}/plan", summary="Changer le plan d'abonnement (et son quota)")
def set_app_plan(
    app_id: int, data: PlanUpdate,
    admin: User = Depends(_manage_apps), db: Session = Depends(get_db),
):
    app = AdminService(db).set_app_plan(admin, app_id, data)
    return success(ApplicationService(db).to_out([app])[0], "Plan modifié")


@router.post("/apps/{app_id}/revoke-keys", summary="Révoquer toutes les clés d'une application")
def revoke_app_keys(
    app_id: int,
    admin: User = Depends(require_permission(Permission.KEY_REVOKE_ALL)),
    db: Session = Depends(get_db),
):
    count = AdminService(db).revoke_all_app_keys(admin, app_id)
    return success({"revoked": count}, f"{count} clé(s) révoquée(s)")
