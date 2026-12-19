"""Documentation de l'API réservée aux développeurs (permission docs:read).

En production, /docs et /openapi.json publics sont désactivés : le contrat
n'est accessible qu'aux utilisateurs authentifiés ayant le droit de le lire.
"""
from fastapi import APIRouter, Depends, Request

from app.api.deps import require_permission
from app.core.permissions import Permission
from app.core.responses import success
from app.models import User

router = APIRouter(prefix="/docs", tags=["Documentation"])


@router.get("/openapi", summary="Contrat OpenAPI complet de la plateforme (développeur)")
def openapi_contract(
    request: Request, _: User = Depends(require_permission(Permission.DOCS_READ))
):
    return success(request.app.openapi(), "Contrat OpenAPI")
