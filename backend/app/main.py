"""FastAPI application factory."""
from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.v1 import router as v1_router
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import RequestLogMiddleware, configure_logging
from app.db.session import engine


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging()
    app = FastAPI(
        title="OneHealth Sentinel API",
        version="0.1.0",
        description="Evidence-grounded multi-source public-health surveillance. Decision support only: "
        "the API never declares outbreaks or makes individual clinical predictions.",
    )
    app.add_middleware(RequestLogMiddleware)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"])
    register_error_handlers(app)

    health = APIRouter(tags=["health"])

    @health.get("/health")
    def liveness():
        return {"status": "ok", "service": "api"}

    @health.get("/health/ready")
    def readiness():
        checks: dict[str, str] = {}
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
                checks["database"] = "ok"
                checks["postgis"] = conn.execute(text("SELECT postgis_version()")).scalar() or "missing"
        except Exception as exc:  # pragma: no cover - reported to caller
            checks["database"] = f"error: {type(exc).__name__}"
        try:
            import redis

            if settings.redis_url:
                redis.Redis.from_url(settings.redis_url, socket_connect_timeout=1).ping()
                checks["redis"] = "ok"
            else:
                checks["redis"] = "not_configured"
        except Exception as exc:
            checks["redis"] = f"error: {type(exc).__name__}"
        checks["llm_provider"] = settings.llm_provider
        ok = checks.get("database") == "ok"
        return {"status": "ok" if ok else "degraded", "checks": checks}

    app.include_router(health)
    app.include_router(health, prefix="/api/v1")
    app.include_router(v1_router, prefix="/api/v1")
    if settings.demo_autoload:
        @app.on_event("startup")
        def _autoload_demo() -> None:
            import threading

            threading.Thread(target=_load_demo_in_background, name="demo-autoload", daemon=True).start()

    return app


def _load_demo_in_background() -> None:
    """Seed and load the synthetic scenario without blocking the port from opening (used by hosted demos)."""
    import logging

    from app.db.session import SessionLocal
    from app.services.demo import load_demo
    from app.services.seed import run_seed

    log = logging.getLogger("sentinel.autoload")
    try:
        with SessionLocal() as db:
            org = run_seed(db)
            if org is not None:
                log.info("demo autoload: %s", load_demo(db, org, run_agents=True))
    except Exception:  # pragma: no cover - logged for the operator
        log.exception("demo autoload failed")


app = create_app()
