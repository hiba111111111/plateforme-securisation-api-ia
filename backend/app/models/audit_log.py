from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models._mixins import utcnow


class AuditLog(Base):
    """Trace des actions d'administration (qui, quoi, sur qui, pourquoi, quand).

    Ne contient JAMAIS de mot de passe, de jeton ni de clé : seulement des identifiants,
    des libellés et le motif saisi par l'admin.
    """

    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_time", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # Copie de l'e-mail : la trace reste lisible même si le compte admin disparaît
    admin_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    admin_email: Mapped[str] = mapped_column(String(255))
    action: Mapped[str] = mapped_column(String(50), index=True)
    target_type: Mapped[str] = mapped_column(String(20))  # "user" | "application"
    target_id: Mapped[int | None] = mapped_column(Integer)
    target_label: Mapped[str | None] = mapped_column(String(255))
    reason: Mapped[str | None] = mapped_column(String(255))
    details: Mapped[str | None] = mapped_column(String(500))
