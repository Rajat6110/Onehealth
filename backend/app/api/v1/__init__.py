from fastapi import APIRouter

from app.api.v1 import admin, agents, alerts, auth, dashboard, ingestion, investigations, observations, reports, research, sampling, signals, sources

router = APIRouter()
for module in (auth, admin, dashboard, sources, ingestion, observations, signals, investigations, agents, sampling, reports, alerts, research):
    router.include_router(module.router)
