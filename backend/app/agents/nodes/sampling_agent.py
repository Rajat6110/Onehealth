"""Sampling intelligence agent: delegates site selection to the mathematical optimiser (never to an LLM)."""
from __future__ import annotations

from app.agents.nodes.base import AgentEnv
from app.agents.state.state import AgentOutput, Finding, InvestigationState


def sampling(env: AgentEnv, state: InvestigationState) -> AgentOutput:
    from app.sampling.engine import OptimizationRequest, optimize_and_store

    g = state["geographic_context"]
    region = [g["area_id"]] + [n["id"] for n in g.get("neighbours", [])]
    req = OptimizationRequest(region_area_ids=region, budget=6.0, max_sites=3, method="greedy",
                              pathogen_id=state["pathogen_context"].get("pathogen_id"), investigation_id=str(env.investigation.id))
    plan = optimize_and_store(env.db, env.investigation.organization_id, req, created_by=None)
    sel = [c for c in plan.candidates if c.selected]
    codes = []
    if sel:
        codes.append(env.tools.register_evidence(
            evidence_type="coverage", source_label=f"Sampling optimiser ({plan.method})", area_id=g["area_id"], classification="CONTEXTUAL",
            dependency_group="sampling", is_synthetic=state.get("is_synthetic", False),
            claim=f"Optimiser selected {len(sel)} registered candidate site(s) within budget {plan.budget:g} for expected information gain {plan.total_information_gain:.2f} nats.",
            payload={"plan_code": plan.code, "selected": [c.site_id for c in sel]}))
    recs = [{"plan_code": plan.code, "site_id": str(c.site_id), "rank": c.rank, "expected_information_gain": c.expected_information_gain,
             "cost": c.cost, "reason": c.reason, "approval_status": plan.status} for c in sel]
    env.sampling_recs = recs
    findings = [Finding(agent="sampling", finding_type="gap", evidence_codes=codes,
                        statement=f"Sampling plan {plan.code} proposes {len(sel)} site(s) (pending human approval).",
                        metrics={"plan": plan.code, "total_information_gain": plan.total_information_gain, "total_cost": plan.total_cost})] if codes else []
    return AgentOutput(agent="sampling", findings=findings,
                       missing_information=[] if sel else [{"item": "Registered candidate sites in the region", "importance": "medium"}],
                       reasoning_summary="Ran budget-constrained information-gain optimisation over registered candidate sites only.",
                       data={"recommendations": recs})
