from enum import StrEnum

from sqlalchemy import Boolean, Enum, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models._mixins import TimestampMixin


class Plan(StrEnum):
    """Niveau d'abonnement (extension facultative : quotas différenciés)."""

    FREE = "free"
    PRO = "pro"
    ENTERPRISE = "enterprise"


class Application(TimestampMixin, Base):
    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("owner_id", "name", name="uq_app_owner_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str | None] = mapped_column(String(500))
    plan: Mapped[Plan] = mapped_column(
        Enum(Plan, values_callable=lambda e: [m.value for m in e], native_enum=False, length=20),
        default=Plan.FREE,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    owner: Mapped["User"] = relationship(back_populates="applications")  # noqa: F821
    api_keys: Mapped[list["ApiKey"]] = relationship(  # noqa: F821
        back_populates="application", cascade="all, delete-orphan"
    )
    quota: Mapped["Quota"] = relationship(  # noqa: F821
        back_populates="application", cascade="all, delete-orphan", uselist=False
    )
