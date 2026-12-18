from fastapi import APIRouter

from app.api.v1 import admin, auth, ingestion, observations, sources

router = APIRouter()
for module in (auth, admin, sources, ingestion, observations):
    router.include_router(module.router)
