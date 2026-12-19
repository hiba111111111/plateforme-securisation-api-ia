from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import require_permission
from app.core.database import get_db
from app.core.permissions import Permission, has_permission
from app.core.responses import success
from app.models import User
from app.services.usage_service import PERIODS, UsageService

router = APIRouter(prefix="/usage", tags=["Supervision"])

_SCOPE = Query("mine", pattern="^(mine|all)$", description="all : toutes les applications (admin)")
_PERIOD = Query("day", pattern=f"^({'|'.join(PERIODS)})$")


@router.get("", summary="Statistiques : appels, refus, latences (moy./p95), quotas consommés, clés")
def usage_stats(
    period: str = _PERIOD,
    scope: str = _SCOPE,
    application_id: int | None = Query(None, gt=0),
    user: User = Depends(require_permission(Permission.USAGE_READ_OWN)),
    db: Session = Depends(get_db),
):
    service = UsageService(db)
    apps, app_ids = service.resolve_scope(user, scope == "all", application_id)
    stats = service.stats(apps, app_ids, period)
    full = has_permission(user.role, Permission.METRICS_READ_OWN)
    if not full:
        # Consommateur : résumé uniquement (pas de métriques techniques)
        for k in ("latency_ms", "by_endpoint"):
            stats.pop(k, None)
    stats["detail_level"] = "full" if full else "summary"
    return success(stats, "Statistiques d'usage")


@router.get("/logs", summary="Historique paginé des appels (développeur, admin)")
def usage_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status_code: int | None = Query(None, ge=100, le=599),
    error_code: str | None = Query(None, max_length=50, pattern=r"^[A-Z_]+$"),
    scope: str = _SCOPE,
    application_id: int | None = Query(None, gt=0),
    user: User = Depends(require_permission(Permission.LOGS_READ_OWN)),
    db: Session = Depends(get_db),
):
    service = UsageService(db)
    _, app_ids = service.resolve_scope(user, scope == "all", application_id)
    data = service.logs_page(
        app_ids, page, page_size,
        include_ip=has_permission(user.role, Permission.USAGE_READ_ALL),
        status_code=status_code, error_code=error_code,
    )
    return success(data, f"{data['total']} appel(s)")
