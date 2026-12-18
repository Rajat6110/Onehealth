# OneHealth Sentinel — Architecture

OneHealth Sentinel is a decision-support platform for public-health analysts. It ingests
aggregated surveillance observations from several sectors (wastewater, clinical aggregates,
animal health, environment, genomic metadata), checks their quality, detects statistical
anomalies, and runs evidence-grounded multi-agent investigations whose output is always
reviewed by a qualified human.

It never diagnoses individuals, never declares an outbreak, and never treats an
LLM statement as evidence.

## 1. Guiding principles

| Principle | How it is enforced |
|---|---|
| Deterministic before generative | Validation, anomaly detection, fusion and sampling optimisation are pure Python/statistics. LLMs only write *summaries* of structured findings. |
| Evidence first | Every agent finding carries `evidence_ids`. The verification agent rejects findings whose evidence ids do not resolve to stored `evidence_items`. |
| Provenance everywhere | Every observation has `source_id`, `provenance_url`, `is_synthetic`, `data_origin`. Synthetic data is labelled in the API and UI. |
| Separation of facts and interpretation | Raw observations, ML outputs (`signal_detections`) and LLM text (`agent_findings.summary`) live in separate tables. |
| Reproducibility | Investigations store the model versions, evidence ids and agent inputs/outputs that produced them. Experiments store a full config hash. |
| Human in the loop | Investigations, sampling plans and reports have explicit review states; nothing leaves `DRAFT` without a reviewer action. |

## 2. Runtime topology

```text
           ┌──────────────────────────── docker compose ────────────────────────────┐
 browser ─▶│  web (Next.js 15, :3000) ──REST──▶ api (FastAPI, :8000)                 │
           │                                     │   │                               │
           │                                     │   └── enqueue ──▶ worker (RQ)     │
           │                                     ▼              ▲                    │
           │                         db (PostgreSQL 16 + PostGIS)   redis (cache,    │
           │                                                        queue, limits)   │
           └─────────────────────────────────────────────────────────────────────────┘
```

* **api** — FastAPI app. Routers → services → repositories → SQLAlchemy models.
* **worker** — RQ worker running the same code base for long jobs (source syncs,
  investigations, experiments). When no worker is running, jobs run inline so tests and
  local development work without it.
* **db** — PostgreSQL with PostGIS. Spatial columns (`geography(Point,4326)`) with GiST
  indexes on sites, areas and observations.
* **redis** — job queue, API rate limiting, short-lived caches (dashboard metrics).

No other infrastructure is used. Object storage is not needed yet: uploaded files are
parsed in memory and only their parsed rows plus a SHA-256 hash are stored.

## 3. Logical pipeline

```text
connectors ─▶ validation engine ─▶ normalisation ─▶ canonical observations (immutable)
                     │                                        │
              quality_assessments                     feature engineering
                                                              │
                                              anomaly detectors (z, EWMA, CUSUM, STL,
                                              change-point, Isolation Forest)
                                                              │
                                                     signal_detections (ML output)
                                                              │
                                         investigation created (human or rule)
                                                              │
                                               LangGraph investigation graph
            coordinator ─▶ {clinical, environmental, genomic, geospatial, animal} agents
                       ─▶ epidemiology agent (hypotheses) ─▶ sampling agent (OR-Tools)
                       ─▶ verification agent ─▶ human review
                                                              │
                                                  reports / alerts / audit log
```

## 4. Folder structure

```text
backend/
  app/
    api/v1/            FastAPI routers, one module per resource
    core/              settings, security (JWT, bcrypt, RBAC), logging, rate limiting, errors
    db/                engine/session, base model
    models/            SQLAlchemy models, grouped by domain
    schemas/           Pydantic request/response schemas
    repositories/      query helpers (filtering, pagination)
    services/          business logic used by routers and tasks
    ingestion/
      connectors/      CDC NWSS, CSV/JSON upload, WAHIS/GLASS/NCBI/IDSP file importers, synthetic
      validators/      deterministic record + batch validation
      normalizers/     source row → canonical observation
      pipelines/       run a connector end to end inside an ingestion_run
    ml/
      anomaly_detection/  robust z, EWMA, CUSUM, STL residual, change-point, isolation forest
      forecasting/        seasonal naive, moving average, Holt-Winters, XGBoost
      fusion/             dependency-aware Bayesian evidence fusion
      graph/              NetworkX heterogeneous surveillance graph
      evaluation/         metrics, benchmark generation, experiment runner
    agents/
      state/           InvestigationState (Pydantic)
      tools/           controlled, read-only data-access tools
      nodes/           one module per agent
      prompts/         prompt templates for the LLM summary step
      graph/           LangGraph wiring + conditional routing
      llm/             provider interface: offline (default), Gemini, OpenRouter
    investigations/    investigation + hypothesis lifecycle
    sampling/          coverage, information gain, optimiser
    reports/           report assembly + PDF/CSV/JSON export
    tasks/             job definitions and the enqueue helper
  migrations/          Alembic
  tests/
apps/web/              Next.js App Router frontend
datasets/              CSV templates, synthetic samples, JSON schemas
research/              benchmark definitions and experiment outputs
docs/                  this documentation
infrastructure/docker  Dockerfiles
```

## 5. Database (entity overview)

```mermaid
erDiagram
  organizations ||--o{ organization_members : has
  users ||--o{ organization_members : joins
  roles ||--o{ organization_members : grants
  roles ||--o{ role_permissions : has
  permissions ||--o{ role_permissions : in
  organizations ||--o{ data_sources : owns
  data_sources ||--o{ source_configurations : configured_by
  data_sources ||--o{ ingestion_runs : runs
  ingestion_runs ||--o{ ingestion_errors : logs
  ingestion_runs ||--|| quality_assessments : assessed_by
  ingestion_runs ||--o{ surveillance_observations : produced
  pathogens ||--o{ pathogen_taxonomy : classified_by
  geographic_areas ||--o{ surveillance_sites : contains
  surveillance_sites ||--o{ surveillance_observations : observed_at
  pathogens ||--o{ surveillance_observations : about
  surveillance_observations ||--o| wastewater_samples : detail
  surveillance_observations ||--o| clinical_aggregates : detail
  surveillance_observations ||--o| animal_health_events : detail
  surveillance_observations ||--o| environmental_samples : detail
  surveillance_observations ||--o| genomic_observations : detail
  signal_models ||--o{ signal_detections : produced
  signal_detections ||--o{ investigations : triggers
  investigations ||--o{ hypotheses : has
  investigations ||--o{ evidence_items : has
  investigations ||--o{ agent_runs : has
  agent_runs ||--o{ agent_findings : produced
  investigations ||--o{ sampling_plans : has
  sampling_plans ||--o{ sampling_candidates : ranks
  sampling_plans ||--o{ sampling_approvals : reviewed_by
  model_registry ||--o{ evaluation_results : evaluated
  research_experiments ||--o{ evaluation_results : produced
```

Full table list and constraints: see [database.md](database.md).

## 6. API

REST under `/api/v1`, documented by OpenAPI at `/docs`. See [api.md](api.md).

## 7. Agents

LangGraph state machine with conditional routing; each agent has its own tool set and a
structured Pydantic output. See [agents.md](agents.md).

## 8. Data sources

CDC NWSS (verified dataset id, SODA API), file importers for WOAH WAHIS, WHO GLASS,
NCBI Pathogen Detection metadata and IDSP publications, generic CSV/JSON upload, and a
synthetic scenario generator. See [data-sources.md](data-sources.md).

## 9. Roadmap (implementation phases)

| Phase | Scope | Acceptance |
|---|---|---|
| 0 | This document, data-source plan | Docs committed |
| 1 | Monorepo, FastAPI, DB + PostGIS, Redis, auth, RBAC, Alembic, Docker, health | `docker compose up` starts api, web, db, redis, worker; `/health` green |
| 2 | Canonical schema, connectors, validation engine, upload, synthetic generator, provenance | A CDC-format file is ingested and queryable |
| 3 | Anomaly detection, baselines, quality engine, signals | A known synthetic event becomes a stored signal |
| 4 | Graph + multi-agent investigation | Multi-source investigation runs end to end with stored evidence |
| 5 | Adaptive sampling | Optimiser selects valid registered candidate sites |
| 6 | Frontend pages | Every page backed by real APIs with loading/empty/error states |
| 7 | Evaluation framework | Experiments reproducible and comparable |
| 8 | Hardening, CI, README | Fresh clone → working demo by following the README |

## 10. Key architectural risks and decisions

* **No reachable CDC endpoint from the build environment.** The connector targets the
  documented Socrata SODA API for a verified dataset id and is tested against recorded
  fixtures. A file-import path accepts a CDC CSV export for offline use.
* **No LLM keys at build time.** The LLM layer is an interface. The default `offline`
  provider produces deterministic, template-based summaries *only from structured findings*
  and is labelled `provider=offline` in every agent run and in the UI.
* **PyTorch / PyTorch Geometric / PyMC not installed by default.** The graph is small and
  there is no graph benchmark yet, so a GNN would be decorative (the brief explicitly
  forbids that). Bayesian fusion uses a closed-form log-odds model with explicit source
  dependency groups; `requirements-research.txt` lists the optional heavy packages for
  future experiments.
* **XGBoost** is installed as `xgboost-cpu` to avoid multi-hundred-MB GPU wheels.
* **GeoPandas** is not used; PostGIS does spatial work server-side and `h3` provides hex
  indexing in Python.
