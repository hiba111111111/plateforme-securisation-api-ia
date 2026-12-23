from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.permissions import permissions_of
from app.core.responses import NO_STORE, success
from app.models import User
from app.services.auth_service import AuthService
from schemas.auth import LoginRequest, PasswordChange, RefreshRequest, RegisterRequest, UserOut

router = APIRouter(prefix="/auth", tags=["Authentification"])


def _user_json(user: User) -> dict:
    data = UserOut.model_validate(user).model_dump(mode="json")
    data["permissions"] = permissions_of(user.role)  # le portail adapte son interface
    return data


@router.post("/register", status_code=201, summary="Créer un compte (développeur ou consommateur)")
def register(data: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    user = AuthService(db).register(data)
    request.state.user_id = user.id  # pour la journalisation
    return success(_user_json(user), "Compte créé", status_code=201)


@router.post("/login", summary="Obtenir un jeton d'accès et un jeton de renouvellement")
def login(data: LoginRequest, request: Request, db: Session = Depends(get_db)):
    user, pair = AuthService(db).login(data, getattr(request.state, "client_ip", None))
    request.state.user_id = user.id  # pour la journalisation
    return success({**pair.model_dump(), "user": _user_json(user)}, "Connexion réussie", headers=NO_STORE)


@router.post("/refresh", summary="Renouveler les jetons (rotation du refresh token)")
def refresh(data: RefreshRequest, db: Session = Depends(get_db)):
    pair = AuthService(db).refresh(data.refresh_token)
    return success(pair.model_dump(), "Jetons renouvelés", headers=NO_STORE)


@router.post("/logout", status_code=204, summary="Révoquer le jeton de renouvellement")
def logout(
    data: RefreshRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    AuthService(db).logout(data.refresh_token, user)
    return Response(status_code=204)


@router.put("/password", summary="Changer son mot de passe (toutes les sessions sont révoquées)")
def change_password(
    data: PasswordChange,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    AuthService(db).change_password(user, data.current_password, data.new_password)
    return success(None, "Mot de passe modifié : reconnectez-vous")


@router.get("/me", summary="Profil de l'utilisateur connecté")
def me(user: User = Depends(get_current_user)):
    return success(_user_json(user), "Profil")
