"""Agrège toutes les routes de la version 1 de l'API."""
from fastapi import APIRouter

from app.core.config import get_settings

from app.api.v1 import admin, ai, applications, auth, docs, health, keys, quotas, usage

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(applications.router)
api_router.include_router(keys.router)
api_router.include_router(ai.router)
api_router.include_router(usage.router)
api_router.include_router(quotas.router)
api_router.include_router(admin.router)
api_router.include_router(docs.router)

if get_settings().BENCHMARK_MODE:  # jamais en production (voir bench.py)
    from app.api.v1 import bench

    api_router.include_router(bench.router)
