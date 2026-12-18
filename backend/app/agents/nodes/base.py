"""Shared agent execution wrapper: run records, validation, LLM summary, failure isolation."""
from __future__ import annotations

import logging
import time
import traceback
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.agents.llm.providers import EV_CODE, LLMClient
from app.agents.prompts.templates import AGENT_SYSTEM
from app.agents.state.state import AgentOutput, InvestigationState
from app.agents.tools.toolbox import ToolBox
from app.db.base import utcnow
from app.models import AgentFinding, AgentRun, EvidenceItem, Investigation

log = logging.getLogger("sentinel.agents")

AGENT_LABELS = {
    "coordinator": "Investigation Coordinator", "clinical": "Clinical Surveillance Agent", "environmental": "Environmental Surveillance Agent",
    "animal_health": "Animal Health Agent", "genomic": "Genomic Surveillance Agent", "geospatial": "Geospatial Agent",
    "epidemiology": "Epidemiology Agent", "sampling": "Sampling Intelligence Agent", "verification": "Independent Verification Agent",
}
AGENT_TIMEOUT_S = 60.0


@dataclass
class AgentEnv:
    db: Session
    tools: ToolBox
    llm: LLMClient
    investigation: Investigation
    run_group: uuid.UUID
    use_llm_summaries: bool = True
    architecture: str = "D"  # A rules | B single agent | C multi-agent | D multi-agent + verification + sampling
    excluded_streams: tuple = ()


def execute(env: AgentEnv, name: str, state: InvestigationState, fn: Callable[[AgentEnv, InvestigationState], AgentOutput],
            input_summary: str = "") -> dict:
    """Run one agent. A failure is recorded and returned as state, never raised."""
    env.tools.current_agent = name
    n_calls_before = len(env.tools.calls)
    run = AgentRun(investigation_id=env.investigation.id, run_group=env.run_group, agent_name=name, status="RUNNING",
                   provider="deterministic", model=None, input_summary=input_summary,
                   input_evidence_codes=[e["code"] for e in state.get("available_evidence", [])])
    env.db.add(run)
    env.db.flush()
    t0 = time.perf_counter()
    updates: dict = {}
    try:
        out = fn(env, state)
        if time.perf_counter() - t0 > AGENT_TIMEOUT_S:
            raise TimeoutError(f"agent exceeded {AGENT_TIMEOUT_S:.0f}s budget")
        out = AgentOutput.model_validate(out.model_dump())  # schema check
        known = {e.code for e in env.db.query(EvidenceItem.code).filter(EvidenceItem.investigation_id == env.investigation.id)}
        bad = [c for f in out.findings for c in f.evidence_codes if c not in known]
        run.validation_status = "VALID" if not bad else "INVALID_EVIDENCE_REFERENCE"
        if bad:
            run.errors = [{"type": "invalid_evidence_reference", "codes": bad}]
        llm_text, prov, model, tokens, calls = None, "deterministic", None, 0, 0
        if env.use_llm_summaries and out.findings:
            res = env.llm.summarize(AGENT_SYSTEM, {"kind": "agent", "agent_label": AGENT_LABELS[name],
                                                   "findings": [f.model_dump() for f in out.findings],
                                                   "missing": out.missing_information})
            llm_text, prov, model, tokens, calls = res.text, res.provider, res.model, res.tokens, res.calls
            if res.error:
                run.errors = (run.errors or []) + [{"type": "llm_fallback", "detail": res.error[:300]}]
            # The LLM summary may only cite evidence that exists.
            cited = set(EV_CODE.findall(llm_text or ""))
            if cited - known:
                run.errors = (run.errors or []) + [{"type": "llm_cited_unknown_evidence", "codes": sorted(cited - known)}]
                llm_text = None
        run.provider, run.model, run.tokens, run.llm_calls = prov, model, tokens, calls
        for f in out.findings:
            env.db.add(AgentFinding(agent_run_id=run.id, investigation_id=env.investigation.id, agent_name=name, finding_type=f.finding_type,
                                    statement=f.statement, evidence_codes=f.evidence_codes, metrics=_jsonable(f.metrics), llm_summary=llm_text))
        run.output = _jsonable(out.model_dump())
        run.reasoning_summary = out.reasoning_summary
        run.status = "SUCCEEDED"
        updates = {
            "agent_findings": state.get("agent_findings", []) + [f.model_dump() for f in out.findings],
            "missing_information": state.get("missing_information", []) + [m | {"agent": name} for m in out.missing_information],
            "completed_agents": state.get("completed_agents", []) + [name],
        }
    except (Exception, ValidationError) as exc:  # failure isolation
        log.exception("agent %s failed", name)
        run.status = "FAILED"
        run.errors = (run.errors or []) + [{"type": type(exc).__name__, "detail": str(exc)[:500], "trace": traceback.format_exc()[-1500:]}]
        run.validation_status = "FAILED"
        updates = {"failed_agents": state.get("failed_agents", []) + [name],
                   "errors": state.get("errors", []) + [{"agent": name, "error": f"{type(exc).__name__}: {exc}"[:300]}]}
    finally:
        run.finished_at = utcnow()
        run.tool_calls = _jsonable(env.tools.calls[n_calls_before:])
        env.db.flush()
    updates["available_evidence"] = evidence_snapshot(env)
    return updates


def evidence_snapshot(env: AgentEnv) -> list[dict]:
    items = env.db.query(EvidenceItem).filter(EvidenceItem.investigation_id == env.investigation.id).order_by(EvidenceItem.code).all()
    return [{"code": e.code, "type": e.evidence_type, "claim": e.claim, "classification": e.classification, "group": e.dependency_group,
             "is_synthetic": e.is_synthetic, "area": e.geographic_area_id, "produced_by": e.produced_by, "payload": e.payload} for e in items]


def _jsonable(x):
    import json

    return json.loads(json.dumps(x, default=str))
