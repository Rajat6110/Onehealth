# API

FastAPI, versioned under `/api/v1`. Interactive OpenAPI docs are served at `/docs` and the schema at
`/openapi.json`. Health check: `GET /health` (reports database and Redis status).

## Conventions

- **Auth.** `POST /api/v1/auth/login` returns a JWT (`Authorization: Bearer …`). Tokens carry the
  user and active organisation; `POST /auth/switch/{slug}` changes organisation.
- **Roles.** `ADMIN`, `RESEARCHER`, `SURVEILLANCE_ANALYST`, `REVIEWER`, `VIEWER`. Each route checks a
  permission (for example `investigations:review`); see `app/core/rbac.py`.
- **Errors.** Always `{"error": {"code", "message", "details"}}` with a matching HTTP status.
- **Pagination.** List endpoints take `page` and `page_size` and return `{items, total, page, page_size}`.
- **Rate limiting.** Per-client limit set by `RATE_LIMIT_PER_MINUTE`.
- **Audit.** Every state-changing call writes an `audit_logs` row.

## Endpoints (70 routes)

| Group | Routes |
| --- | --- |
| Auth | `POST /auth/login`, `POST /auth/register`, `GET /auth/me`, `POST /auth/switch/{organization_slug}` |
| Admin | `GET/PATCH /organizations/current`, `GET /organizations`, `GET/POST /users`, `PATCH /users/{member_id}`, `GET /admin/roles`, `GET /admin/audit`, `GET /admin/config` |
| Dashboard | `GET /dashboard/summary`, `GET /dashboard/activity` |
| Sources | `GET /sources`, `GET /sources/{id}`, `PUT /sources/{id}/config`, `POST /sources/{id}/sync`, `POST /sources/{id}/disable`, `POST /sources/{id}/enable`, `GET /sources/{id}/runs` |
| Ingestion | `POST /ingestion/uploads/preview`, `POST /ingestion/uploads/{preview_id}/confirm`, `POST /ingestion/synthetic`, `GET /ingestion`, `GET /ingestion/{run_id}`, `GET /ingestion/{run_id}/errors.csv`, `POST /ingestion/{run_id}/rollback` |
| Observations | `GET /observations`, `GET /observations/series`, `GET /observations/geojson`, `GET /observations/{id}`, `GET /sites`, `GET /reference/pathogens`, `GET /reference/areas` |
| Signals | `GET /signals`, `POST /signals/detect`, `GET /signals/{id}`, `POST /signals/{id}/review` |
| Investigations | `GET/POST /investigations`, `POST /investigations/{id}/run`, `GET /investigations/{id}`, `GET /investigations/{id}/evidence`, `GET /investigations/{id}/hypotheses`, `POST /investigations/{id}/review` |
| Agents | `GET /agents`, `GET /agents/runs`, `GET /agents/runs/{run_id}` |
| Sampling | `POST /sampling/optimize`, `GET /sampling/recommendations`, `GET /sampling/coverage`, `GET /sampling/{plan_id}`, `POST /sampling/{plan_id}/decision` |
| Alerts | `GET /alerts`, `POST /alerts/read-all`, `POST /alerts/{alert_id}` |
| Reports | `GET/POST /reports`, `GET /reports/{code}`, `POST /reports/{code}/approve`, `GET /reports/{code}/export?format=pdf|json|csv` |
| Research | `GET /research/benchmarks`, `GET/POST /research/experiments`, `GET /research/experiments/{code}`, `GET /research/models`, `POST /research/models/{id}/status`, `GET /research/evaluations` |

Long jobs (source sync, investigations, experiments) run on the RQ worker when
`WORKER_ENABLED=true`; otherwise they run inline so the API still works without Redis.
