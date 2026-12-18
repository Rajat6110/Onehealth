"""Independent verification agent: checks that every conclusion is backed by stored evidence."""
from __future__ import annotations

import re
import uuid

from app.agents.nodes.base import AgentEnv
from app.agents.state.state import AgentOutput, Finding, InvestigationState
from app.models import AgentFinding, EvidenceItem, Hypothesis, SurveillanceObservation

FORBIDDEN = [r"\boutbreak (is|has been)? ?confirmed\b", r"\bconfirmed outbreak\b", r"\bdeclare[sd]? an? outbreak\b", r"\bcaused by\b",
             r"\bprove[sn]?\b", r"\btransmi(tted|ssion) (from|between)\b", r"\bdefinitely\b", r"\bdiagnos(e|is|ed)\b"]
NUM = re.compile(r"(?<![A-Z]-)\b\d+(?:\.\d+)?\b")


def verify(env: AgentEnv, state: InvestigationState) -> AgentOutput:
    inv = env.investigation
    evidence = {e.code: e for e in env.db.query(EvidenceItem).filter_by(investigation_id=inv.id)}
    findings_db = env.db.query(AgentFinding).filter_by(investigation_id=inv.id).all()
    issues: list[dict] = []
    unsupported = 0
    for f in findings_db:
        status = "VERIFIED"
        missing = [c for c in f.evidence_codes if c not in evidence]
        if not f.evidence_codes or missing:
            status, unsupported = "UNSUPPORTED", unsupported + 1
            issues.append({"type": "unsupported_claim", "finding": f.statement[:160], "agent": f.agent_name, "missing_codes": missing})
        for text, label in ((f.statement, "statement"), (f.llm_summary or "", "llm_summary")):
            for pat in FORBIDDEN:
                if re.search(pat, text, re.IGNORECASE):
                    status = "REJECTED_OVERCLAIM"
                    issues.append({"type": "overclaim", "agent": f.agent_name, "field": label, "pattern": pat, "text": text[:160]})
        if f.llm_summary:
            structured = " ".join(f2.statement + " " + str(f2.metrics) for f2 in findings_db if f2.agent_run_id == f.agent_run_id)
            structured += " " + " ".join(evidence[c].claim for c in f.evidence_codes if c in evidence)
            stray = [n for n in NUM.findall(f.llm_summary) if n not in structured]
            if stray:
                issues.append({"type": "llm_unverified_numbers", "agent": f.agent_name, "numbers": stray[:5]})
                f.llm_summary = None  # discard generated prose that introduces numbers absent from structured data
        f.verification_status = status
    # evidence integrity: observations exist, are not retracted, synthetic label is consistent, attribution present
    for code, e in evidence.items():
        if e.observation_ids:
            rows = env.db.query(SurveillanceObservation.id, SurveillanceObservation.is_synthetic, SurveillanceObservation.is_retracted).filter(
                SurveillanceObservation.id.in_(e.observation_ids)).all()
            found = {r.id for r in rows}
            if len(found) < len(set(e.observation_ids)):
                issues.append({"type": "dangling_observation_reference", "evidence": code, "missing": len(set(e.observation_ids)) - len(found)})
            if any(r.is_retracted for r in rows):
                issues.append({"type": "retracted_observation_used", "evidence": code})
            if any(r.is_synthetic for r in rows) and not e.is_synthetic:
                issues.append({"type": "synthetic_mislabelled_as_real", "evidence": code})
                e.is_synthetic = True
        if not e.source_label:
            issues.append({"type": "missing_attribution", "evidence": code})
        if e.observed_at and inv.time_end and e.observed_at > inv.time_end.replace(tzinfo=e.observed_at.tzinfo) + __import__("datetime").timedelta(days=14):
            issues.append({"type": "date_outside_window", "evidence": code})
    hyps = env.db.query(Hypothesis).filter_by(investigation_id=inv.id).all()
    for h in hyps:
        bad = [c for c in (h.supporting_evidence_codes or []) + (h.contradicting_evidence_codes or []) if c not in evidence]
        if bad:
            issues.append({"type": "hypothesis_unknown_evidence", "hypothesis": h.code, "codes": bad})
            h.verification_status = "INSUFFICIENT_EVIDENCE"
        elif h.status == "SUPPORTED" and h.contradicting_evidence_codes:
            h.verification_status = "PARTIALLY_SUPPORTED"
        elif h.status == "SUPPORTED":
            h.verification_status = "VERIFIED"
        elif h.status == "CONTRADICTED":
            h.verification_status = "CONTRADICTED"
        else:
            h.verification_status = "INSUFFICIENT_EVIDENCE"
        if h.status not in ("SUPPORTED", "CONTRADICTED", "UNRESOLVED"):
            issues.append({"type": "invalid_hypothesis_status", "hypothesis": h.code, "status": h.status})
    groups = {e.dependency_group for e in evidence.values() if e.classification == "SUPPORTING"} - {None}
    h1 = next((h for h in hyps if h.code == "H1"), None)
    contradictions = state.get("identified_contradictions", [])
    if unsupported or any(i["type"] in ("overclaim", "synthetic_mislabelled_as_real", "hypothesis_unknown_evidence") for i in issues):
        overall = "PARTIALLY_SUPPORTED"
    elif h1 and h1.status == "CONTRADICTED":
        overall = "CONTRADICTED"
    elif len(evidence) < 3 or len(groups) < 1:
        overall = "INSUFFICIENT_EVIDENCE"
    elif contradictions or (h1 and h1.status == "UNRESOLVED"):
        overall = "REQUIRES_HUMAN_REVIEW"
    else:
        overall = "VERIFIED"
    synthetic = any(e.is_synthetic for e in evidence.values())
    code = None
    if evidence:
        code = sorted(evidence)[0]
    out_findings = []
    if code:
        out_findings.append(Finding(agent="verification", finding_type="observation", evidence_codes=[code],
                                    statement=f"Verification {overall}: {len(findings_db)} findings checked, {unsupported} unsupported, {len(issues)} issue(s); "
                                              f"{len(groups)} independent supporting source group(s)."
                                              + (" All evidence is synthetic (SIMULATED)." if synthetic else ""),
                                    metrics={"overall": overall, "issues": len(issues), "unsupported": unsupported, "synthetic": synthetic}))
    env.verification_result = {"overall": overall, "issues": issues, "checked_findings": len(findings_db), "unsupported": unsupported,
                               "independent_supporting_groups": len(groups), "synthetic": synthetic,
                               "anomaly_not_outbreak": "Detection of a statistical anomaly is not confirmation of an outbreak; human review is required."}
    return AgentOutput(agent="verification", findings=out_findings, missing_information=[],
                       reasoning_summary="Checked evidence references, observation integrity, synthetic labelling, attribution, dates, hypothesis consistency and over-claiming language.")


_ = uuid
