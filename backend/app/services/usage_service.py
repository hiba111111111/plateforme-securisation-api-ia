"""Supervision : usage, refus, latences (moyenne / p95), quotas consommés, clés actives."""
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.core.permissions import Permission, has_permission
from app.core.rate_limiter import WINDOWS, quota_limiter
from app.core.responses import AppError
from app.core.timeutils import as_aware, utcnow
from app.models import Application, User
from app.services.application_service import ApplicationService
from repositories.application_repository import ApplicationRepository
from repositories.usage_repository import UsageRepository

# période → (durée, taille d'un intervalle de la courbe en secondes)
PERIODS: dict[str, tuple[timedelta, int]] = {
    "hour": (timedelta(hours=1), 60),
    "day": (timedelta(days=1), 3600),
    "week": (timedelta(days=7), 86400),
    "month": (timedelta(days=30), 86400),
}


def percentile(values: list[float], p: float) -> float | None:
    """Percentile par la méthode du rang le plus proche (nearest-rank)."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return round(ordered[rank - 1], 2)


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


def _bucket(ts: datetime, size: int) -> str:
    epoch = int(as_aware(ts).timestamp())
    return datetime.fromtimestamp(epoch - epoch % size, tz=as_aware(ts).tzinfo).isoformat()


class UsageService:
    def __init__(self, db: Session):
        self.db = db
        self.usage = UsageRepository(db)
        self.apps = ApplicationRepository(db)
        self.app_service = ApplicationService(db)

    def resolve_scope(
        self, user: User, scope_all: bool, application_id: int | None
    ) -> tuple[list[Application], list[int] | None]:
        """Retourne (applications concernées, filtre d'IDs ; None = pas de filtre)."""
        if application_id is not None:
            app = self.app_service.get_accessible(
                user, application_id, admin_perm=Permission.USAGE_READ_ALL
            )
            return [app], [app.id]
        if scope_all:
            if not has_permission(user.role, Permission.USAGE_READ_ALL):
                raise AppError(403, "FORBIDDEN", "Permission insuffisante")
            return self.apps.list_all(), None
        apps = self.apps.list_for_owner(user.id)
        return apps, [a.id for a in apps]

    # ---------- Statistiques ----------
    def stats(self, apps: list[Application], app_ids: list[int] | None, period: str) -> dict:
        span, bucket_size = PERIODS[period]
        now = utcnow()
        since = now - span
        rows = self.usage.rows_since(since, app_ids)

        total = len(rows)
        success = sum(1 for r in rows if r.status_code < 400)
        refused = sum(1 for r in rows if 400 <= r.status_code < 500)
        errors = sum(1 for r in rows if r.status_code >= 500)

        durations = [r.duration_ms for r in rows]
        gateway = [r.gateway_ms for r in rows if r.gateway_ms is not None]
        inference = [r.inference_ms for r in rows if r.inference_ms is not None]

        timeline: dict[str, dict] = defaultdict(lambda: {"calls": 0, "refused": 0, "errors": 0})
        by_endpoint: dict[str, dict] = defaultdict(lambda: {"calls": 0, "refused": 0, "durations": []})
        calls_per_app: Counter = Counter()
        for r in rows:
            b = timeline[_bucket(r.timestamp, bucket_size)]
            e = by_endpoint[r.endpoint]
            b["calls"] += 1
            e["calls"] += 1
            e["durations"].append(r.duration_ms)
            if r.status_code >= 500:
                b["errors"] += 1
            elif r.status_code >= 400:
                b["refused"] += 1
                e["refused"] += 1
            if r.application_id is not None:
                calls_per_app[r.application_id] += 1

        return {
            "period": period,
            "from": since.isoformat(),
            "to": now.isoformat(),
            "totals": {
                "calls": total,
                "success": success,
                "refused": refused,
                "errors": errors,
                "refusal_rate": round(refused / total, 4) if total else 0.0,
            },
            "latency_ms": {
                "avg": _mean(durations),
                "p95": percentile(durations, 95),
                "max": round(max(durations), 2) if durations else None,
                "avg_gateway": _mean(gateway),
                "p95_gateway": percentile(gateway, 95),
                "avg_inference": _mean(inference),
                "p95_inference": percentile(inference, 95),
            },
            "by_status": dict(sorted(Counter(str(r.status_code) for r in rows).items())),
            "refusals_by_reason": dict(
                Counter(r.error_code for r in rows if r.error_code).most_common()
            ),
            "by_endpoint": sorted(
                (
                    {
                        "endpoint": ep,
                        "calls": v["calls"],
                        "refused": v["refused"],
                        "avg_ms": _mean(v["durations"]),
                        "p95_ms": percentile(v["durations"], 95),
                    }
                    for ep, v in by_endpoint.items()
                ),
                key=lambda x: -x["calls"],
            ),
            "timeline": [{"bucket": k, **v} for k, v in sorted(timeline.items())],
            "applications": self._applications(apps, calls_per_app),
        }

    def _applications(self, apps: list[Application], calls: Counter) -> list[dict]:
        key_counts = self.apps.active_key_counts([a.id for a in apps])
        out = []
        for a in apps:
            used = quota_limiter.usage(f"app:{a.id}", list(WINDOWS))
            limits = (
                {"minute": a.quota.per_minute, "hour": a.quota.per_hour, "day": a.quota.per_day}
                if a.quota
                else {}
            )
            out.append(
                {
                    "id": a.id,
                    "name": a.name,
                    "plan": a.plan.value,
                    "is_active": a.is_active,
                    "owner_id": a.owner_id,
                    "active_keys": key_counts.get(a.id, 0),
                    "calls_in_period": calls.get(a.id, 0),
                    "quota": {
                        w: {
                            "limit": limits.get(w),
                            "used": used[w],
                            "ratio": round(used[w] / limits[w], 4) if limits.get(w) else None,
                        }
                        for w in WINDOWS
                    },
                }
            )
        return out

    # ---------- Historique ----------
    def logs_page(self, app_ids, page, page_size, include_ip: bool, **filters) -> dict:
        items, total = self.usage.page(app_ids, page, page_size, **filters)
        fields = [
            "id", "timestamp", "request_id", "application_id", "user_id", "key_prefix",
            "auth_method", "method", "endpoint", "status_code", "error_code",
            "duration_ms", "gateway_ms", "inference_ms",
        ]
        if include_ip:  # donnée personnelle : visible par l'admin uniquement
            fields.append("client_ip")
        return {
            "items": [
                {
                    f: (as_aware(getattr(i, f)).isoformat() if f == "timestamp" else getattr(i, f))
                    for f in fields
                }
                for i in items
            ],
            "page": page,
            "page_size": page_size,
            "total": total,
            "pages": math.ceil(total / page_size) if total else 0,
        }
