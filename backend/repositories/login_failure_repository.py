from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.timeutils import as_aware, utcnow
from app.models import LoginFailure


class LoginFailureRepository:
    def __init__(self, db: Session):
        self.db = db

    def get(self, email: str, ip: str) -> LoginFailure | None:
        return self.db.scalar(
            select(LoginFailure).where(LoginFailure.email == email, LoginFailure.ip == ip)
        )

    def get_or_create(self, email: str, ip: str) -> LoginFailure:
        row = self.get(email, ip)
        if row is None:
            row = LoginFailure(email=email, ip=ip, failures=0)
            self.db.add(row)
        return row

    def clear(self, email: str, ip: str | None = None) -> None:
        q = delete(LoginFailure).where(LoginFailure.email == email)
        if ip is not None:
            q = q.where(LoginFailure.ip == ip)
        self.db.execute(q)

    def latest_lock(self, email: str) -> datetime | None:
        """Fin du verrou le plus tardif encore actif pour cet e-mail (toutes adresses)."""
        until = self.db.scalar(
            select(func.max(LoginFailure.locked_until)).where(
                LoginFailure.email == email, LoginFailure.locked_until > utcnow()
            )
        )
        return as_aware(until)

    def purge_before(self, cutoff: datetime) -> int:
        """Supprime les compteurs inactifs dont le verrou est terminé."""
        result = self.db.execute(
            delete(LoginFailure).where(
                LoginFailure.updated_at < cutoff,
                (LoginFailure.locked_until.is_(None)) | (LoginFailure.locked_until < utcnow()),
            )
        )
        self.db.commit()
        return result.rowcount
