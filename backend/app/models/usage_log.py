from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models._mixins import utcnow


class UsageLog(Base):
    """Trace d'un appel. NE contient JAMAIS de jeton, clé ou mot de passe :
    la clé est identifiée uniquement par son préfixe public."""

    __tablename__ = "usage_logs"
    __table_args__ = (
        Index("ix_usage_app_time", "application_id", "timestamp"),
        Index("ix_usage_time", "timestamp"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    request_id: Mapped[str] = mapped_column(String(36))

    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    application_id: Mapped[int | None] = mapped_column(
        ForeignKey("applications.id", ondelete="SET NULL")
    )
    key_prefix: Mapped[str | None] = mapped_column(String(20))
    auth_method: Mapped[str | None] = mapped_column(String(10))  # "jwt" | "api_key" | None

    method: Mapped[str] = mapped_column(String(10))
    endpoint: Mapped[str] = mapped_column(String(255))
    status_code: Mapped[int] = mapped_column(Integer)
    duration_ms: Mapped[float] = mapped_column(Float)  # temps total côté serveur
    gateway_ms: Mapped[float | None] = mapped_column(Float)  # auth clé + quota
    inference_ms: Mapped[float | None] = mapped_column(Float)  # temps du modèle IA
    client_ip: Mapped[str | None] = mapped_column(String(45))
    error_code: Mapped[str | None] = mapped_column(String(50))  # ex: RATE_LIMIT_EXCEEDED
