from datetime import datetime, timezone
from typing import Annotated

from pydantic import AfterValidator


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_aware(dt: datetime | None) -> datetime | None:
    """SQLite renvoie des dates « naïves » : on les considère en UTC."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# Dates renvoyées par l'API : toujours avec le fuseau UTC (SQLite le perd)
UtcDatetime = Annotated[datetime, AfterValidator(as_aware)]
