from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.timeutils import UtcDatetime
from app.models.application import Plan


class ApplicationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")  # le plan n'est PAS choisi par l'utilisateur

    name: str = Field(min_length=3, max_length=100, pattern=r"^[\w\- .]+$")
    description: str | None = Field(default=None, max_length=500)

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 3:
            raise ValueError("Le nom doit contenir au moins 3 caractères")
        return v


class QuotaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    per_minute: int
    per_hour: int
    per_day: int


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    plan: Plan
    is_active: bool
    owner_id: int
    created_at: UtcDatetime
    quota: QuotaOut | None
    active_keys: int = 0
