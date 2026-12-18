# Database

PostgreSQL 16 with PostGIS 3.4. The schema is managed by Alembic (`backend/migrations`). The first
migration creates the `postgis` extension, every table, and explicit GiST indexes on geography
columns. `alembic upgrade head` and `alembic downgrade base` are both tested.

All tenant data carries `organization_id`; every query in the API is scoped to the caller's
organisation through `app/api/deps.py`. Observations, sites, signals and evidence carry
`is_synthetic` and `data_origin` (for example `API`, `FILE_IMPORT`, `USER_UPLOAD`, `SIMULATED`) so simulated data can
never be shown as real.

## Tables (39)

| Area | Tables |
| --- | --- |
| Identity and access | `users`, `organizations`, `organization_members`, `roles`, `permissions`, `role_permissions` (via seed), `audit_logs` |
| Reference data | `pathogens`, `pathogen_taxonomy`, `geographic_areas` (PostGIS centroid), `animal_species` |
| Sources and ingestion | `data_sources`, `source_configurations`, `dataset_versions`, `ingestion_runs`, `ingestion_errors` |
| Surveillance (canonical model) | `surveillance_sites` (geography point), `surveillance_observations` (one row per measured value, with provenance, units, quality flags, retraction flag), `wastewater_samples`, `clinical_aggregates`, `environmental_samples`, `animal_health_events`, `genomic_observations`, `quality_assessments` |
| Intelligence | `signal_models`, `signal_detections`, `investigations`, `evidence_items`, `hypotheses`, `agent_runs`, `agent_findings` |
| Operations | `sampling_plans`, `sampling_candidates`, `sampling_approvals`, `alerts`, `reports` |
| Research | `model_registry`, `research_experiments`, `evaluation_results` |

## Key rules enforced in code

- **Provenance.** Every observation links to the `ingestion_run` and `dataset_version` that produced
  it, plus the raw source record id. Rolling back a run marks its observations `retracted=true`
  rather than deleting them, so earlier analyses stay explainable.
- **Aggregates only.** Clinical tables store counts per area and period. Uploads with
  patient-level columns (name, address, date of birth, MRN and similar) are rejected, and counts
  below `MIN_GROUP_SIZE` (default 5) are suppressed on display.
- **Evidence.** `evidence_items` must reference observations, signals or ingestion runs. Agent text
  is stored in `agent_findings`, never as evidence.
- **Codes.** Human-readable codes (`SIG-2026-0001`, `INV-…`, `PLAN-…`, `RPT-…`, `EXP-…`) are unique
  per organisation and year.

## Local setup

```bash
docker compose up -d db redis
cd backend && alembic upgrade head && python -m app.cli demo
```
