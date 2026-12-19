from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.responses import AppError, success

router = APIRouter(tags=["Santé"])


@router.get("/health", summary="Vérifier que l'API et la base répondent")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        raise AppError(503, "DATABASE_UNAVAILABLE", "Base de données indisponible")
    return success({"status": "ok", "database": "ok"}, "Service opérationnel")
