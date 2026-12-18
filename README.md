# OneHealth Sentinel

Multi-agent public-health intelligence, early-warning and adaptive surveillance platform.
It brings together aggregated wastewater, clinical, animal-health, environmental and genomic
surveillance data, flags unusual patterns, investigates them with a team of evidence-grounded
agents, proposes where to sample next, and keeps a human reviewer in charge of every conclusion.

> **Decision support only.** Sentinel does not diagnose individuals, declare outbreaks or act on
> its own. Every claim cites stored evidence, AI-written text is never treated as evidence, and
> simulated data is always labelled `SIMULATED`.

## What is in the box

| Part | Stack |
| --- | --- |
| Web app (`apps/web`) | Next.js 15, TypeScript, Tailwind v4, TanStack Query, MapLibre, Recharts |
| API (`backend/app`) | FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, JWT auth with roles |
| Data | PostgreSQL 16 + PostGIS, Redis + RQ worker for long jobs |
| Analytics | pandas, NumPy, statsmodels, scikit-learn, XGBoost, NetworkX, OR-Tools |
| Agents | LangGraph workflow; LLM provider is pluggable (offline by default, Gemini or OpenRouter) |

Pages: landing, sign-in, registration, onboarding, dashboard, surveillance explorer, signals,
alerts, investigations, agent operations, sampling planner, reports, data observatory, research
lab, settings.

## Quick start (Docker)

```bash
cp .env.example .env
# set JWT_SECRET to a long random value:
python -c "import secrets; print(secrets.token_urlsafe(48))"
docker compose up --build
```

- Web app: http://localhost:3000
- API and OpenAPI docs: http://localhost:8000/docs
- Health: http://localhost:8000/health

On start the API runs migrations and, with `SEED_COMMAND=demo`, loads a synthetic demonstration
scenario, runs detection and opens two investigations so every page has something to show.

### Demo accounts

`admin@sentinel.demo`, `analyst@sentinel.demo`, `researcher@sentinel.demo`,
`reviewer@sentinel.demo`, `viewer@sentinel.demo`. Password: the value of `DEMO_PASSWORD`, or
`sentinel-demo-2026` in development when it is empty. In production no demo accounts are created
unless `DEMO_PASSWORD` is set.

## Local development without Docker for the apps

```bash
docker compose up -d db redis

cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
alembic upgrade head
python -m app.cli demo          # or: python -m app.cli seed (accounts and reference data only)
uvicorn app.main:app --reload --port 8000

cd ../apps/web
npm install
npm run dev                     # proxies /api to http://localhost:8000
```

## Environment variables

See `.env.example` for the full list. The important ones:

| Variable | Purpose |
| --- | --- |
| `JWT_SECRET` | Required, at least 32 characters. Placeholders are rejected when `ENVIRONMENT=production`. |
| `DATABASE_URL`, `REDIS_URL` | Connections. |
| `WORKER_ENABLED` | `true` runs syncs, investigations and experiments on the RQ worker; `false` runs them inline. |
| `DEMO_PASSWORD`, `SEED_COMMAND` | Demo accounts and whether to load the synthetic scenario. |
| `LLM_PROVIDER` | `offline` (default), `gemini` or `openrouter`. |
| `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `LLM_MODEL` | Only needed for a live LLM. Server-side only. |
| `SOCRATA_APP_TOKEN` | Optional, raises CDC API rate limits. |
| `MAX_UPLOAD_MB`, `RATE_LIMIT_PER_MINUTE`, `MIN_GROUP_SIZE` | Limits and privacy. |

## Data sources

| Source | Status |
| --- | --- |
| CDC NWSS wastewater metrics (`2ew6-ywp6`) | Live connector via the Socrata API, plus CSV import with the same columns. The live path is tested with mocked responses only (see limitations). The viral activity level dataset (`atcp-73re`) is registered but disabled until its columns are verified. |
| WOAH WAHIS, WHO GLASS, NCBI Pathogen Detection, India IDSP | File importers for exports you download from each source. |
| CSV / JSON upload | Column mapping, validation, preview, confirm, error report and rollback. |
| Synthetic generator | Seeded scenarios, always stored as `SIMULATED`. |

Templates and a CDC-format example are in `datasets/samples`. See `docs/data-sources.md`.

## Tests

```bash
cd backend && pytest -q -p no:logging        # needs PostGIS; uses database sentinel_test
cd apps/web && npx tsc --noEmit && npx next build
cd apps/web && npx playwright test           # needs the API (with demo data) on :8000 and the web app on :3000
```

GitHub Actions (`.github/workflows/ci.yml`) runs lint, migrations up and down, the backend suite,
the frontend type-check and build, and the Playwright tests.

## Documentation

- [Architecture](docs/architecture.md)
- [Database](docs/database.md)
- [API](docs/api.md)
- [Agents](docs/agents.md)
- [Data sources](docs/data-sources.md)
- [Research methodology](docs/research-methodology.md)
- [Evaluation](docs/evaluation.md)
- [Security](docs/security.md)
- [Known limitations and roadmap](docs/limitations.md)
