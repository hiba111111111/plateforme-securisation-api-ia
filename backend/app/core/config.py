"""Configuration centralisée, lue depuis les variables d'environnement / .env.

Aucun secret n'a de valeur par défaut : l'application refuse de démarrer
si JWT_SECRET_KEY ou API_KEY_PEPPER sont absents ou trop courts.
"""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]  # racine du projet


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    APP_NAME: str = "API Security Platform"
    ENVIRONMENT: Literal["development", "test", "production"] = "development"
    API_V1_PREFIX: str = "/api/v1"

    DATABASE_URL: str = "sqlite:///./apisec.db"

    # Secrets obligatoires (pas de valeur par défaut)
    JWT_SECRET_KEY: str = Field(min_length=32)
    API_KEY_PEPPER: str = Field(min_length=32)

    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=15, gt=0)
    REFRESH_TOKEN_EXPIRE_DAYS: int = Field(default=7, gt=0)

    MAX_LOGIN_ATTEMPTS: int = Field(default=5, gt=0)
    LOCKOUT_MINUTES: int = Field(default=15, gt=0)

    ADMIN_EMAIL: str | None = None
    ADMIN_PASSWORD: str | None = None

    CORS_ORIGINS: str = "http://localhost:8501"

    # Limitation par IP des routes d'authentification (anti force brute multi-comptes)
    AUTH_RATE_LIMIT_PER_MINUTE: int = Field(default=20, gt=0)
    # Secret partagé avec le portail : seul un appel qui le présente peut transmettre l'IP
    # réelle du navigateur (X-Forwarded-For). Vide : l'IP vue est celle de la connexion TCP.
    PORTAL_PROXY_SECRET: str | None = Field(default=None, min_length=32)
    # Taille maximale d'un corps de requête (octets)
    MAX_BODY_BYTES: int = Field(default=64 * 1024, gt=0)

    # Conservation des journaux d'usage (jours) : purge automatique au démarrage
    USAGE_LOG_RETENTION_DAYS: int = Field(default=90, gt=0)

    # Routes /bench (mesure de performance). JAMAIS en production.
    BENCHMARK_MODE: bool = False

    # Service IA
    AI_ENABLED: bool = True
    AI_MODEL_NAME: str = "lxyuan/distilbert-base-multilingual-cased-sentiments-student"
    AI_CONFIDENCE_THRESHOLD: float = Field(default=0.6, ge=0, le=1)
    AI_MAX_TEXT_LENGTH: int = Field(default=2000, gt=0)

    @field_validator("PORTAL_PROXY_SECRET", mode="before")
    @classmethod
    def _empty_secret_is_disabled(cls, v):
        return v or None  # « PORTAL_PROXY_SECRET= » vide : fonction désactivée

    @field_validator("JWT_ALGORITHM")
    @classmethod
    def _allowed_alg(cls, v: str) -> str:
        if v not in {"HS256", "HS384", "HS512"}:
            raise ValueError("JWT_ALGORITHM doit être HS256, HS384 ou HS512")
        return v

    @model_validator(mode="after")
    def _no_benchmark_in_production(self):
        if self.BENCHMARK_MODE and self.ENVIRONMENT == "production":
            raise ValueError("BENCHMARK_MODE est interdit en production")
        return self

    @model_validator(mode="after")
    def _strong_admin_password(self):
        p = self.ADMIN_PASSWORD
        if p and not (len(p) >= 10 and any(c.islower() for c in p)
                      and any(c.isupper() for c in p) and any(c.isdigit() for c in p)):
            raise ValueError("ADMIN_PASSWORD : 10 caractères minimum, minuscule, majuscule, chiffre")
        return self

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
