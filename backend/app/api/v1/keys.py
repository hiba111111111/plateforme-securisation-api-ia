from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import require_permission
from app.core.database import get_db
from app.core.permissions import Permission
from app.core.responses import NO_STORE, success
from app.models import User
from app.services.api_key_service import ApiKeyService
from schemas.api_key import ApiKeyCreate, ApiKeyOut

router = APIRouter(prefix="/keys", tags=["Clés API"])


def _out(key) -> dict:
    return ApiKeyOut.model_validate(key).model_dump(mode="json")


@router.post("", status_code=201, summary="Générer une clé API (affichée une seule fois)")
def create_key(
    data: ApiKeyCreate,
    user: User = Depends(require_permission(Permission.KEY_CREATE_OWN)),
    db: Session = Depends(get_db),
):
    key, raw = ApiKeyService(db).create(user, data)
    return success(
        {
            "api_key": raw,
            "key": _out(key),
            "warning": "Copiez cette clé maintenant : elle ne sera plus jamais affichée.",
        },
        "Clé API créée",
        status_code=201,
        headers=NO_STORE,  # empêche la mise en cache de la réponse contenant la clé
    )


@router.get("", summary="Lister mes clés (préfixe uniquement)")
def list_keys(
    application_id: int | None = Query(None, gt=0),
    user: User = Depends(require_permission(Permission.APP_READ_OWN)),
    db: Session = Depends(get_db),
):
    keys = ApiKeyService(db).list_for(user, application_id)
    return success([_out(k) for k in keys], f"{len(keys)} clé(s)")


@router.delete("/{key_id}", status_code=204, summary="Révoquer une clé immédiatement")
def revoke_key(
    key_id: int,
    user: User = Depends(require_permission(Permission.KEY_REVOKE_OWN)),
    db: Session = Depends(get_db),
):
    ApiKeyService(db).revoke(user, key_id)
    return Response(status_code=204)
