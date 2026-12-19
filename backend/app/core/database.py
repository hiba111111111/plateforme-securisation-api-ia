"""Moteur SQLAlchemy, session et dépendance FastAPI."""
from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings

settings = get_settings()

_is_sqlite = settings.DATABASE_URL.startswith("sqlite")

engine = create_engine(
    settings.DATABASE_URL,
    # timeout : attente max (s) d'un verrou d'écriture SQLite avant « database is locked »
    connect_args={"check_same_thread": False, "timeout": 30} if _is_sqlite else {},
    pool_pre_ping=True,
)

if _is_sqlite:
    @event.listens_for(engine, "connect")
    def _configure_sqlite(dbapi_conn, _):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")  # désactivées par défaut dans SQLite
        if ":memory:" not in settings.DATABASE_URL and settings.DATABASE_URL != "sqlite://":
            # WAL : les lectures ne bloquent plus les écritures (et inversement).
            # Indispensable sous charge concurrente (révélé par le test de charge).
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Crée les tables (prototype). En production, utiliser des migrations Alembic."""
    from app import models  # noqa: F401 — enregistre les modèles

    Base.metadata.create_all(bind=engine)
