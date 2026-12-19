"""Schémas Pydantic : validation stricte des entrées d'authentification."""
import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.permissions import Role

PASSWORD_MIN, PASSWORD_MAX = 10, 128


def _normalize_email(v: str) -> str:
    return v.strip().lower()


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")  # refuse tout champ inattendu (ex: "is_active")

    email: EmailStr = Field(max_length=255)
    full_name: str = Field(min_length=2, max_length=100)
    password: str = Field(min_length=PASSWORD_MIN, max_length=PASSWORD_MAX)
    # Règle : l'auto-inscription ne peut JAMAIS créer un administrateur
    role: Role = Role.CONSUMER

    _norm_email = field_validator("email", mode="after")(_normalize_email)

    @field_validator("full_name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Le nom doit contenir au moins 2 caractères")
        return v

    @field_validator("password")
    @classmethod
    def _password_policy(cls, v: str) -> str:
        if not (re.search(r"[a-z]", v) and re.search(r"[A-Z]", v) and re.search(r"\d", v)):
            raise ValueError(
                "Le mot de passe doit contenir une minuscule, une majuscule et un chiffre"
            )
        return v

    @field_validator("role")
    @classmethod
    def _no_self_admin(cls, v: Role) -> Role:
        if v == Role.ADMIN:
            raise ValueError("Le rôle administrateur ne peut pas être choisi à l'inscription")
        return v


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
    created_at: datetime
    last_login_at: datetime | None = None


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int  # secondes de validité du jeton d'accès
