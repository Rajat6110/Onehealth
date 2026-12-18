# Agents

The investigation workflow is a LangGraph state machine (`backend/app/agents/graph/workflow.py`).
Each node is an agent with its own tools (`app/agents/tools/toolbox.py`) and a structured Pydantic
output (`app/agents/state/state.py`). Agents read only database records; anything they claim must
cite evidence codes that point at real observations, signals or ingestion runs.

## Nodes

| Agent | Role | Output |
| --- | --- | --- |
| Coordinator | Plans which specialists apply from the streams that have data near the signal | ordered specialist list |
| Environmental / wastewater | Trend, persistence, sampling cadence and site coverage | evidence items |
| Clinical | Aggregated syndromic or case counts and testing volume (detects testing changes) | evidence items |
| Animal health | Animal event counts for the same pathogen and area | evidence items |
| Genomic | Lineage or resistance observations | evidence items |
| Geospatial | Neighbouring-area signals (distance-weighted, not causal) | evidence items |
| Epidemiology | Builds competing hypotheses (genuine change, random variation, reporting artefact, measurement fault, testing change, environmental dilution, confounding) and scores them with dependency-aware Bayesian fusion | hypotheses |
| Sampling | Calls the optimiser for the area (never chooses sites itself) | sampling plan |
| Verification | Independently re-checks every cited evidence code, flags unsupported or contradicted claims, may route to a follow-up round | verification result |
| Human review | The workflow ends at `AWAITING_REVIEW`; only a reviewer can approve a summary | — |

Routing is conditional: specialists without data are skipped, epidemiology runs once evidence is
gathered, sampling runs only when uncertainty is high, and verification can send the case back for
one follow-up round.

## Hypothesis lifecycle

Each hypothesis is `SUPPORTED`, `CONTRADICTED` or `UNRESOLVED` with supporting and contradicting
evidence codes and the evidence that is still missing. The investigation then becomes
`SUPPORTED`, `CONTRADICTED` or `REQUIRES_HUMAN_REVIEW`. Reviewer actions: approve summary, request
additional evidence, request further sampling, reject an unsupported conclusion, close.

## LLM use

`LLM_PROVIDER` selects `offline` (default, deterministic templates, no network), `gemini` or
`openrouter`. Keys are read from `GEMINI_API_KEY` / `OPENROUTER_API_KEY` on the server only. The
LLM writes narrative text from structured findings; it never computes statistics, chooses
sampling sites, or creates evidence. Every agent run records the provider, model, prompt version
and timings in `agent_runs`.

## Architecture variants (for research)

| Variant | Description |
| --- | --- |
| A | Statistics only: detection and fusion, no agents |
| B | Single agent: coordinator plus epidemiology, no specialists |
| C | Multi-agent without independent verification |
| D | Full multi-agent with verification (default) |
| D_no_clinical | D with the clinical stream removed, to test robustness |
