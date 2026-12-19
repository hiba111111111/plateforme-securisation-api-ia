from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, Enum, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models._mixins import TimestampMixin


class KeyStatus(StrEnum):
    ACTIVE = "active"
    REVOKED = "revoked"


class ApiKey(TimestampMixin, Base):
    """Clé API. Seule l'empreinte (hash) est stockée : la clé en clair
    n'est affichée qu'une fois, à la création."""

    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    # Préfixe public (ex: "sk_3f9a1c2b") : identifie la clé dans l'UI et les logs
    prefix: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    key_hash: Mapped[str] = mapped_column(String(128))  # HMAC-SHA256(pepper, clé)
    status: Mapped[KeyStatus] = mapped_column(
        Enum(KeyStatus, values_callable=lambda e: [m.value for m in e], native_enum=False, length=20),
        default=KeyStatus.ACTIVE,
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    application: Mapped["Application"] = relationship(back_populates="api_keys")  # noqa: F821
