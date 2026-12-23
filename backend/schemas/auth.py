"""Schémas Pydantic : validation stricte des entrées d'authentification."""
import re

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.permissions import Role
from app.core.timeutils import UtcDatetime

PASSWORD_MIN, PASSWORD_MAX = 10, 128


def _normalize_email(v: str) -> str:
    return v.strip().lower()


def _password_policy(v: str) -> str:
    """Politique commune : inscription, changement et réinitialisation du mot de passe."""
    if not (re.search(r"[a-z]", v) and re.search(r"[A-Z]", v) and re.search(r"\d", v)):
        raise ValueError("Le mot de passe doit contenir une minuscule, une majuscule et un chiffre")
    return v


def _clean_name(v: str) -> str:
    """Nom affiché : inscription et gestion des comptes par l'admin."""
    v = v.strip()
    if len(v) < 2:
        raise ValueError("Le nom doit contenir au moins 2 caractères")
    # Interdit le Markdown (liens, images) qui serait affiché dans la page de l'admin
    if not re.fullmatch(r"[\w '’.\-]+", v):
        raise ValueError("Le nom contient des caractères non autorisés")
    return v


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")  # refuse tout champ inattendu (ex: "is_active")

    email: EmailStr = Field(max_length=255)
    full_name: str = Field(min_length=2, max_length=100)
    password: str = Field(min_length=PASSWORD_MIN, max_length=PASSWORD_MAX)
    # Règle : l'auto-inscription ne peut JAMAIS créer un administrateur
    role: Role = Role.CONSUMER

    _norm_email = field_validator("email", mode="after")(_normalize_email)

    _name = field_validator("full_name")(_clean_name)

    _password = field_validator("password")(_password_policy)

    @field_validator("role")
    @classmethod
    def _no_self_admin(cls, v: Role) -> Role:
        if v == Role.ADMIN:
            raise ValueError("Le rôle administrateur ne peut pas être choisi à l'inscription")
        return v


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=PASSWORD_MAX)
    new_password: str = Field(min_length=PASSWORD_MIN, max_length=PASSWORD_MAX)

    _policy = field_validator("new_password")(_password_policy)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=255)
    password: str = Field(min_length=1, max_length=PASSWORD_MAX)

    _norm_email = field_validator("email", mode="after")(_normalize_email)


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(min_length=20, max_length=200)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    role: Role
    is_active: bool
    created_at: UtcDatetime
    last_login_at: UtcDatetime | None = None


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int  # secondes de validité du jeton d'accès
