from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.config import get_settings

_MAX = get_settings().AI_MAX_TEXT_LENGTH


class SentimentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=_MAX, description=f"Texte à analyser (≤ {_MAX} caractères)")

    @field_validator("text")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Le texte ne peut pas être vide")
        if not any(c.isalpha() for c in v):
            raise ValueError("Le texte doit contenir au moins une lettre")
        return v
