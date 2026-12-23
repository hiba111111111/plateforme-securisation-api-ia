from app.core.timeutils import UtcDatetime
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.core.permissions import Role
from app.models.application import Plan
from schemas.auth import _clean_name, _normalize_email


class QuotaUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    per_minute: int = Field(ge=1, le=10_000)
    per_hour: int = Field(ge=1, le=1_000_000)
    per_day: int = Field(ge=1, le=10_000_000)

    @model_validator(mode="after")
    def _coherent(self):
        if not (self.per_minute <= self.per_hour <= self.per_day):
            raise ValueError("Les limites doivent respecter : par minute ≤ par heure ≤ par jour")
        return self


class StatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool
    reason: str | None = Field(default=None, max_length=255)


class RoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Role


class PlanUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan: Plan
    apply_default_quota: bool = True  # remplace le quota par celui du plan


class PasswordReset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=255)


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: UtcDatetime
    admin_id: int | None
    admin_email: str
    action: str
    target_type: str
    target_id: int | None
    target_label: str | None
    reason: str | None
    details: str | None


class UserCreate(BaseModel):
    """Création d'un compte par l'admin : le mot de passe est généré (temporaire)."""
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=255)
    full_name: str = Field(min_length=2, max_length=100)
    role: Role = Role.CONSUMER  # l'admin peut créer un autre administrateur

    _norm_email = field_validator("email", mode="after")(_normalize_email)
    _name = field_validator("full_name")(_clean_name)


class UserUpdate(BaseModel):
    """Modification d'un compte par l'admin (nom, e-mail) ; au moins un champ."""
    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, min_length=2, max_length=100)
    email: EmailStr | None = Field(default=None, max_length=255)

    @field_validator("full_name")
    @classmethod
    def _name(cls, v):
        return None if v is None else _clean_name(v)

    @field_validator("email", mode="after")
    @classmethod
    def _email(cls, v):
        return None if v is None else _normalize_email(v)

    @model_validator(mode="after")
    def _not_empty(self):
        if self.full_name is None and self.email is None:
            raise ValueError("Indiquez au moins un champ à modifier : full_name ou email")
        return self
