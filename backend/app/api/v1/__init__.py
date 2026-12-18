from fastapi import APIRouter

from app.api.v1 import admin, agents, auth, ingestion, investigations, observations, sampling, signals, sources

router = APIRouter()
for module in (auth, admin, sources, ingestion, observations, signals, investigations, agents, sampling):
    router.include_router(module.router)
