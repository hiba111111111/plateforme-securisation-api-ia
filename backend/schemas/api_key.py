from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.plans import MAX_KEY_LIFETIME_DAYS
from app.core.timeutils import UtcDatetime
from app.models.api_key import KeyStatus


class ApiKeyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    application_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=100)
    # None = pas d'expiration ; sinon entre 1 et 365 jours
    expires_in_days: int | None = Field(default=None, ge=1, le=MAX_KEY_LIFETIME_DAYS)

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Le nom de la clé ne peut pas être vide")
        return v


class ApiKeyOut(BaseModel):
    """Représentation publique d'une clé : JAMAIS la clé ni son empreinte."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    application_id: int
    name: str
    prefix: str
    status: KeyStatus
    created_at: UtcDatetime
    expires_at: UtcDatetime | None
    revoked_at: UtcDatetime | None
    last_used_at: UtcDatetime | None
