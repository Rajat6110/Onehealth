import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://sentinel:sentinel@localhost:5432/sentinel_test")
os.environ.setdefault("LLM_PROVIDER", "offline")
os.environ.setdefault("WORKER_ENABLED", "false")
os.environ.setdefault("RATE_LIMIT_PER_MINUTE", "1000")

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db.session import SessionLocal, engine  # noqa: E402

REFERENCE_TABLES = {"pathogens", "pathogen_taxonomy", "geographic_areas", "animal_species", "roles", "permissions",
                    "role_permissions", "signal_models", "alembic_version", "spatial_ref_sys"}
DEMO_PASSWORD = "sentinel-demo-2026"


@pytest.fixture(scope="session", autouse=True)
def _schema():
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "migrations"))
    command.upgrade(cfg, "head")
    yield


def _truncate():
    with engine.begin() as conn:
        tables = [r[0] for r in conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public'"))]
        victims = [t for t in tables if t not in REFERENCE_TABLES]
        if victims:
            conn.execute(text("TRUNCATE " + ", ".join(f'"{t}"' for t in victims) + " CASCADE"))


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    """Each test starts with empty rate-limit windows, so a fast run never trips the login limit."""
    from app.core import ratelimit

    ratelimit._memory.clear()
    r = ratelimit._client()
    if r is not None:
        for key in r.scan_iter("rl:*"):
            r.delete(key)
    yield


@pytest.fixture()
def db():
    _truncate()
    from app.services.seed import run_seed

    with SessionLocal() as session:
        run_seed(session)
        yield session


@pytest.fixture()
def client(db):
    from app.main import app

    with TestClient(app) as c:
        yield c


def login(client, email="admin@sentinel.demo", password=DEMO_PASSWORD) -> dict:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def admin_headers(client):
    return login(client)


@pytest.fixture()
def analyst_headers(client):
    return login(client, "analyst@sentinel.demo")


@pytest.fixture()
def reviewer_headers(client):
    return login(client, "reviewer@sentinel.demo")


@pytest.fixture()
def viewer_headers(client):
    return login(client, "viewer@sentinel.demo")
