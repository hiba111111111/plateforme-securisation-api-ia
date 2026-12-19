"""Quotas par défaut selon le niveau d'abonnement (extension facultative de la fiche).

Chaque nouvelle application reçoit le quota de son plan ; l'administrateur
peut ensuite le modifier via PUT /api/v1/quotas/{app_id}.
"""
from dataclasses import dataclass

from app.models.application import Plan


@dataclass(frozen=True)
class PlanLimits:
    per_minute: int
    per_hour: int
    per_day: int


PLAN_LIMITS: dict[Plan, PlanLimits] = {
    Plan.FREE: PlanLimits(per_minute=10, per_hour=100, per_day=1_000),
    Plan.PRO: PlanLimits(per_minute=60, per_hour=1_000, per_day=10_000),
    Plan.ENTERPRISE: PlanLimits(per_minute=300, per_hour=10_000, per_day=100_000),
}

# Garde-fous contre les abus
MAX_APPS_PER_USER = 10
MAX_ACTIVE_KEYS_PER_APP = 5
MAX_KEY_LIFETIME_DAYS = 365
