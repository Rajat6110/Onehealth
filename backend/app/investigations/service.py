"""Investigation lifecycle: creation, multi-agent execution and human review."""
from __future__ import annotations

import logging
import uuid
from datetime import timedelta

from sqlalchemy.orm import Session

from app.agents.graph.workflow import build_graph
from app.agents.llm.providers import EV_CODE, LLMClient
from app.agents.nodes.base import AgentEnv
from app.agents.prompts.templates import INVESTIGATION_SYSTEM
from app.agents.tools.toolbox import ToolBox
from app.core.errors import AppError, NotFound
from app.db.base import utcnow
from app.models import Alert, EvidenceItem, GeographicArea, Hypothesis, Investigation, Pathogen, SignalDetection, SignalModel
from app.services.detection import next_code

log = logging.getLogger("sentinel.investigations")
AGENTS_VERSION = "agents-1.0"

REVIEW_ACTIONS = {
    "approve_summary": ("SUMMARY_APPROVED", {"AWAITING_REVIEW"}),
    "request_evidence": ("ADDITIONAL_EVIDENCE_REQUESTED", {"AWAITING_REVIEW", "SUMMARY_APPROVED", "SAMPLING_REQUESTED"}),
    "reject_conclusion": ("CONCLUSION_REJECTED", {"AWAITING_REVIEW", "SUMMARY_APPROVED"}),
    "request_sampling": ("SAMPLING_REQUESTED", {"AWAITING_REVIEW", "SUMMARY_APPROVED", "ADDITIONAL_EVIDENCE_REQUESTED"}),
    "close": ("CLOSED", {"AWAITING_REVIEW", "SUMMARY_APPROVED", "ADDITIONAL_EVIDENCE_REQUESTED", "CONCLUSION_REJECTED", "SAMPLING_REQUESTED", "INITIAL_TRIAGE", "AGENT_RUN_FAILED"}),
}
RUNNABLE = {"INITIAL_TRIAGE", "AWAITING_REVIEW", "ADDITIONAL_EVIDENCE_REQUESTED", "SAMPLING_REQUESTED", "AGENT_RUN_FAILED", "CONCLUSION_REJECTED"}


def _hist(inv: Investigation, event: str, user=None, **details) -> None:
    inv.history = (inv.history or []) + [{"at": utcnow().isoformat(), "event": event, "user": str(user.id) if user else None, **details}]


def create_from_signal(db: Session, org_id: uuid.UUID, signal_id: str, user=None, title: str | None = None, objective: str | None = None) -> Investigation:
    sig = db.query(SignalDetection).filter(SignalDetection.organization_id == org_id,
                                           (SignalDetection.id == _uuid(signal_id)) | (SignalDetection.code == signal_id)).one_or_none()
    if sig is None:
        raise NotFound("Signal")
    existing = db.query(Investigation).filter(Investigation.triggering_signal_id == sig.id, Investigation.status != "CLOSED").first()
    if existing:
        raise AppError("already_investigating", f"Signal is already linked to open investigation {existing.code}", 409, {"investigation_id": str(existing.id)})
    area = db.get(GeographicArea, sig.geographic_area_id) if sig.geographic_area_id else None
    pathogen = db.get(Pathogen, sig.pathogen_id) if sig.pathogen_id else None
    inv = Investigation(code=next_code(db, "INV", Investigation, org_id), organization_id=org_id,
                        title=title or f"Unusual {sig.observation_type} observation — {pathogen.name if pathogen else 'unspecified pathogen'} — {area.name if area else 'unknown area'}",
                        objective=objective or f"Assess whether signal {sig.code} reflects a change in pathogen activity or an alternative explanation.",
                        status="INITIAL_TRIAGE", triggering_signal_id=sig.id, pathogen_id=sig.pathogen_id, geographic_area_id=sig.geographic_area_id,
                        time_start=sig.window_start - timedelta(weeks=4), time_end=sig.window_end, created_by=user.id if user else None,
                        is_synthetic=sig.is_synthetic)
    _hist(inv, "created", user, signal=sig.code)
    db.add(inv)
    sig.status = "LINKED"
    db.flush()
    return inv


def create_manual(db: Session, org_id: uuid.UUID, *, title: str, objective: str, area_id: str | None, pathogen_id: str | None, user=None) -> Investigation:
    inv = Investigation(code=next_code(db, "INV", Investigation, org_id), organization_id=org_id, title=title, objective=objective, status="INITIAL_TRIAGE",
                        geographic_area_id=area_id, pathogen_id=pathogen_id, created_by=user.id if user else None,
                        time_end=utcnow(), time_start=utcnow() - timedelta(weeks=8))
    _hist(inv, "created", user, manual=True)
    db.add(inv)
    db.flush()
    return inv


def run_investigation(db: Session, inv: Investigation, user=None, use_llm: bool = True, llm: LLMClient | None = None,
                      architecture: str = "D", excluded_streams: tuple = ()) -> Investigation:
    if inv.status not in RUNNABLE:
        raise AppError("not_runnable", f"Investigations in status {inv.status} cannot be re-run", 409)
    inv.status = "AGENTS_RUNNING"
    db.query(Hypothesis).filter_by(investigation_id=inv.id).delete()  # hypotheses are re-derived; evidence and runs stay for audit
    _hist(inv, "agents_started", user)
    db.commit()
    llm = llm or LLMClient()
    run_group = uuid.uuid4()
    env = AgentEnv(db=db, tools=ToolBox(db, inv.organization_id, inv.id), llm=llm, investigation=inv, run_group=run_group, use_llm_summaries=use_llm,
                   architecture=architecture, excluded_streams=tuple(excluded_streams))

    def finalize(state):
        hyps = state.get("competing_hypotheses", [])
        supported = sorted([h for h in hyps if h["status"] == "SUPPORTED"], key=lambda h: -(h.get("support_score") or 0.5))
        evidence = db.query(EvidenceItem).filter_by(investigation_id=inv.id).all()
        groups = {e.dependency_group for e in evidence} - {None}
        area = state.get("geographic_context", {}).get("area_name")
        payload = {"kind": "investigation", "pathogen": state.get("pathogen_context", {}).get("pathogen_id") or "unspecified pathogen", "place": area,
                   "window": f"{state['temporal_context']['window_start'][:10]} to {state['temporal_context']['window_end'][:10]}" if state.get("temporal_context") else "",
                   "n_evidence": len(evidence), "n_groups": len(groups), "leading_hypothesis": supported[0] if supported else None,
                   "hypotheses": [{k: h[k] for k in ("code", "title", "status", "assessment")} for h in hyps],
                   "verification_status": state.get("verification_status", "REQUIRES_HUMAN_REVIEW"), "is_synthetic": state.get("is_synthetic")}
        narrative = llm.summarize(INVESTIGATION_SYSTEM, payload) if use_llm else None
        known = {e.code for e in evidence}
        text = narrative.text if narrative else None
        if text and set(EV_CODE.findall(text)) - known:
            text = None
        inv.summary = {
            "headline": f"{len(supported)} supported, {sum(1 for h in hyps if h['status'] == 'CONTRADICTED')} contradicted, "
                        f"{sum(1 for h in hyps if h['status'] == 'UNRESOLVED')} unresolved explanation(s)",
            "leading_hypothesis": supported[0]["code"] if supported else None, "narrative": text, "narrative_is_ai_generated": bool(narrative and narrative.provider != "offline"),
            "narrative_provider": narrative.provider if narrative else None, "verification_status": state.get("verification_status"),
            "verification": state.get("verification", {}), "fusion": state.get("fusion", {}), "contradictions": state.get("identified_contradictions", []),
            "missing_information": _dedupe_missing(state.get("missing_information", [])), "sampling_recommendations": state.get("sampling_recommendations", []),
            "planned_agents": state.get("planned_agents", []), "completed_agents": state.get("completed_agents", []),
            "failed_agents": state.get("failed_agents", []), "skipped_agents": state.get("skipped_agents", []),
            "routing_rationale": state.get("routing_rationale", []), "is_synthetic": state.get("is_synthetic", False), "architecture": architecture,
            "disclaimer": "Decision support only. Statistical anomalies and agent findings are not outbreak confirmation and require qualified human review.",
        }
        inv.verification_status = state.get("verification_status")
        inv.requires_human_review = True
        inv.status = "AWAITING_REVIEW"
        snap = {k: v for k, v in state.items() if k not in ("available_evidence",)}
        inv.state_snapshot = _jsonable(snap | {"run_group": str(run_group)})
        model = db.query(SignalModel).filter_by(name="ensemble").first()
        prov, mdl = llm.label
        inv.model_versions = {"detector": f"{model.name}@{model.version}" if model else None, "agents": AGENTS_VERSION, "llm_provider": prov,
                              "llm_model": mdl, "sampling": "info-gain-1.0", "run_group": str(run_group)}
        _hist(inv, "agents_completed", user, run_group=str(run_group), verification=inv.verification_status,
              failed=state.get("failed_agents", []))
        db.add(Alert(organization_id=inv.organization_id, alert_type="pending_review", severity="warning",
                     title=f"{inv.code} is ready for human review", body=inv.summary["headline"], entity_type="investigation", entity_id=str(inv.id)))
        return {"requires_human_review": True}

    graph = build_graph(env, finalize)
    initial = {"investigation_id": str(inv.id), "run_group": str(run_group),
               "triggering_signal_ids": [str(inv.triggering_signal_id)] if inv.triggering_signal_id else [], "available_evidence": [],
               "agent_findings": [], "missing_information": [], "completed_agents": [], "failed_agents": [], "errors": [], "follow_up_round": 0,
               "competing_hypotheses": [], "identified_contradictions": [], "sampling_recommendations": [], "requires_human_review": True}
    try:
        graph.invoke(initial, {"recursion_limit": 40})
        db.commit()
    except Exception as exc:
        log.exception("investigation graph failed")
        db.rollback()
        inv = db.get(Investigation, inv.id)
        inv.status = "AGENT_RUN_FAILED"
        _hist(inv, "agents_failed", user, error=f"{type(exc).__name__}: {exc}"[:300])
        db.commit()
    db.refresh(inv)
    return inv


def review(db: Session, inv: Investigation, action: str, note: str, user) -> Investigation:
    if action not in REVIEW_ACTIONS:
        raise AppError("invalid_action", f"Unknown review action {action}")
    target, allowed = REVIEW_ACTIONS[action]
    if inv.status not in allowed:
        raise AppError("invalid_transition", f"Cannot {action.replace('_', ' ')} while the investigation is {inv.status}", 409)
    if action in ("reject_conclusion", "close", "request_evidence") and not note.strip():
        raise AppError("note_required", "A reviewer note is required for this action")
    inv.status = target
    inv.reviewer_id = user.id
    if action == "close":
        inv.final_decision = note[:60] if len(note) <= 60 else "CLOSED_WITH_NOTE"
        for h in inv.hypotheses:
            h.status = "CLOSED"
    elif action == "approve_summary":
        inv.final_decision = "SUMMARY_APPROVED"
        for h in inv.hypotheses:
            if h.status in ("SUPPORTED", "CONTRADICTED", "UNRESOLVED"):
                h.assessment = f"{h.assessment} [Human review: summary approved]"
                h.status = "HUMAN_REVIEW"
    elif action == "reject_conclusion":
        inv.summary = {**(inv.summary or {}), "rejected_by_reviewer": True, "rejection_note": note}
    _hist(inv, f"review:{action}", user, note=note)
    db.add(Alert(organization_id=inv.organization_id, alert_type="investigation_update", severity="info",
                 title=f"{inv.code}: {action.replace('_', ' ')}", body=note[:300], entity_type="investigation", entity_id=str(inv.id)))
    db.flush()
    return inv


def job_run_investigation(investigation_id: str, user_id: str | None = None) -> dict:
    from app.db.session import SessionLocal
    from app.models import User

    with SessionLocal() as db:
        inv = db.get(Investigation, uuid.UUID(investigation_id))
        user = db.get(User, uuid.UUID(user_id)) if user_id else None
        inv = run_investigation(db, inv, user)
        return {"investigation_id": str(inv.id), "status": inv.status, "verification_status": inv.verification_status}


def _dedupe_missing(items):
    seen, out = set(), []
    for m in items:
        k = m.get("item")
        if k and k not in seen:
            seen.add(k)
            out.append(m)
    return out


def _uuid(x):
    try:
        return uuid.UUID(str(x))
    except ValueError:
        return None


def _jsonable(x):
    import json

    return json.loads(json.dumps(x, default=str))
