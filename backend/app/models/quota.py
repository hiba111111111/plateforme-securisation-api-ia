from sqlalchemy import CheckConstraint, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models._mixins import TimestampMixin


class Quota(TimestampMixin, Base):
    """Limites d'appels par application (minute / heure / jour)."""

    __tablename__ = "quotas"
    __table_args__ = (
        CheckConstraint("per_minute > 0 AND per_hour > 0 AND per_day > 0", name="ck_quota_positive"),
        CheckConstraint("per_minute <= per_hour AND per_hour <= per_day", name="ck_quota_order"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), unique=True
    )
    per_minute: Mapped[int] = mapped_column(Integer)
    per_hour: Mapped[int] = mapped_column(Integer)
    per_day: Mapped[int] = mapped_column(Integer)

    application: Mapped["Application"] = relationship(back_populates="quota")  # noqa: F821
