from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.timeutils import utcnow
from app.models import ApiKey, Application, KeyStatus


class ApiKeyRepository:
    def __init__(self, db: Session):
        self.db = db

    def get(self, key_id: int) -> ApiKey | None:
        return self.db.get(ApiKey, key_id)

    def get_by_prefix(self, prefix: str) -> ApiKey | None:
        return self.db.scalar(select(ApiKey).where(ApiKey.prefix == prefix))

    def prefix_exists(self, prefix: str) -> bool:
        return self.db.scalar(select(ApiKey.id).where(ApiKey.prefix == prefix)) is not None

    def count_active(self, application_id: int) -> int:
        return self.db.scalar(
            select(func.count())
            .select_from(ApiKey)
            .where(
                ApiKey.application_id == application_id,
                ApiKey.status == KeyStatus.ACTIVE,
                or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > utcnow()),
            )
        )

    def list_for_owner(self, owner_id: int, application_id: int | None = None) -> list[ApiKey]:
        q = (
            select(ApiKey)
            .join(Application, ApiKey.application_id == Application.id)
            .where(Application.owner_id == owner_id)
        )
        if application_id is not None:
            q = q.where(ApiKey.application_id == application_id)
        return list(self.db.scalars(q.order_by(ApiKey.id)))

    def add(self, key: ApiKey) -> ApiKey:
        self.db.add(key)
        self.db.flush()
        return key
