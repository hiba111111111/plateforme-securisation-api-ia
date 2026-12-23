from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.timeutils import utcnow
from app.models import ApiKey, Application, KeyStatus


class ApplicationRepository:
    def __init__(self, db: Session):
        self.db = db

    def get(self, app_id: int) -> Application | None:
        return self.db.get(Application, app_id)

    def list_for_owner(self, owner_id: int) -> list[Application]:
        return list(
            self.db.scalars(
                select(Application)
                .where(Application.owner_id == owner_id)
                .options(selectinload(Application.quota))
                .order_by(Application.id)
            )
        )

    def list_all(self) -> list[Application]:
        return list(
            self.db.scalars(
                select(Application).options(selectinload(Application.quota)).order_by(Application.id)
            )
        )

    def count_for_owner(self, owner_id: int) -> int:
        return self.db.scalar(
            select(func.count()).select_from(Application).where(Application.owner_id == owner_id)
        )

    def name_exists(self, owner_id: int, name: str) -> bool:
        # casefold() en Python : lower() de SQLite ignore les lettres accentuées
        names = self.db.scalars(select(Application.name).where(Application.owner_id == owner_id))
        return any(n.casefold() == name.casefold() for n in names)

    def active_key_counts(self, app_ids: list[int]) -> dict[int, int]:
        if not app_ids:
            return {}
        rows = self.db.execute(
            select(ApiKey.application_id, func.count())
            .where(
                ApiKey.application_id.in_(app_ids),
                ApiKey.status == KeyStatus.ACTIVE,
                or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > utcnow()),
            )
            .group_by(ApiKey.application_id)
        )
        return dict(rows.all())

    def add(self, app: Application) -> Application:
        self.db.add(app)
        self.db.flush()
        return app
