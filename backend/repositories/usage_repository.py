from datetime import datetime

from sqlalchemy import Select, delete, func, select
from sqlalchemy.orm import Session

from app.models import UsageLog


class UsageRepository:
    def __init__(self, db: Session):
        self.db = db

    @staticmethod
    def _scoped(query: Select, app_ids: list[int] | None) -> Select:
        """app_ids=None : tous les journaux (admin). Sinon : uniquement ces applications."""
        if app_ids is not None:
            query = query.where(UsageLog.application_id.in_(app_ids))
        return query

    def rows_since(self, since: datetime, app_ids: list[int] | None, limit: int = 200_000):
        q = select(
            UsageLog.timestamp,
            UsageLog.application_id,
            UsageLog.endpoint,
            UsageLog.status_code,
            UsageLog.error_code,
            UsageLog.duration_ms,
            UsageLog.gateway_ms,
            UsageLog.inference_ms,
        ).where(UsageLog.timestamp >= since)
        return self.db.execute(self._scoped(q, app_ids).limit(limit)).all()

    def page(
        self,
        app_ids: list[int] | None,
        page: int,
        page_size: int,
        status_code: int | None = None,
        error_code: str | None = None,
        application_id: int | None = None,
    ) -> tuple[list[UsageLog], int]:
        q = self._scoped(select(UsageLog), app_ids)
        if status_code is not None:
            q = q.where(UsageLog.status_code == status_code)
        if error_code is not None:
            q = q.where(UsageLog.error_code == error_code)
        if application_id is not None:
            q = q.where(UsageLog.application_id == application_id)
        total = self.db.scalar(select(func.count()).select_from(q.subquery()))
        items = self.db.scalars(
            q.order_by(UsageLog.id.desc()).offset((page - 1) * page_size).limit(page_size)
        )
        return list(items), total

    def quota_consuming_calls_since(self, since: datetime) -> list[tuple[int, datetime]]:
        """(application_id, horodatage) des appels qui ont consommé du quota : authentifiés
        par clé API et ni refusés avant le quota (401, 403, 429) ni en erreur serveur (rendus)."""
        rows = self.db.execute(
            select(UsageLog.application_id, UsageLog.timestamp).where(
                UsageLog.timestamp >= since,
                UsageLog.application_id.is_not(None),
                UsageLog.auth_method == "api_key",
                UsageLog.status_code < 500,
                UsageLog.status_code.not_in((401, 403, 429)),
            )
        )
        return list(rows.all())

    def purge_before(self, cutoff: datetime) -> int:
        result = self.db.execute(delete(UsageLog).where(UsageLog.timestamp < cutoff))
        self.db.commit()
        return result.rowcount
