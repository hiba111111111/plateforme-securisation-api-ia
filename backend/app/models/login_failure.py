from datetime import datetime

from sqlalchemy import DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models._mixins import utcnow


class LoginFailure(Base):
    """Échecs de connexion par couple (e-mail, IP).

    Le blocage vise l'attaquant (son adresse) et non le compte entier : un tiers ne peut
    plus bloquer le vrai propriétaire en tapant 5 mauvais mots de passe depuis ailleurs.
    Les e-mails inconnus sont comptés de la même façon : la réponse (401 puis 429) ne
    révèle donc pas si un compte existe.
    """

    __tablename__ = "login_failures"
    __table_args__ = (UniqueConstraint("email", "ip", name="uq_login_failure_email_ip"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), index=True)  # en minuscules
    ip: Mapped[str] = mapped_column(String(45))
    failures: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
