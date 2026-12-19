from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.permissions import Role
from app.models.application import Plan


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
