"""Report assembly and export (JSON, CSV, PDF). Draft AI text is labelled; nothing is published automatically."""
from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.errors import AppError, NotFound
from app.models import (
    DataSource,
    GeographicArea,
    IngestionRun,
    Investigation,
    QualityAssessment,
    Report,
    ResearchExperiment,
    SamplingPlan,
    SignalDetection,
)
from app.models import SurveillanceObservation as Obs
from app.services.detection import next_code

REPORT_TYPES = ("surveillance_summary", "investigation", "signal", "sampling", "data_quality", "model_evaluation")
LIMITATIONS = [
    "Statistical anomalies and agent findings are decision support, not outbreak confirmation.",
    "Associations in space and time do not establish causation.",
    "Results depend on the completeness and timeliness of source reporting.",
]


def _attribution(db: Session, source_ids) -> list[dict]:
    srcs = db.query(DataSource).filter(DataSource.id.in_(list(source_ids))).all() if source_ids else []
    return [{"source": s.name, "url": s.homepage_url, "license": s.license, "synthetic": s.is_synthetic} for s in srcs]


def build(db: Session, org_id: uuid.UUID, report_type: str, entity_id: str | None, params: dict | None = None) -> dict:
    params = params or {}
    if report_type not in REPORT_TYPES:
        raise AppError("invalid_report_type", f"Use one of {', '.join(REPORT_TYPES)}")
    areas = {a.id: a.name for a in db.query(GeographicArea.id, GeographicArea.name)}
    if report_type == "investigation":
        inv = db.query(Investigation).filter(Investigation.organization_id == org_id, (Investigation.code == entity_id)).one_or_none()
        if inv is None:
            raise NotFound("Investigation")
        s = inv.summary or {}
        ai = bool(s.get("narrative_is_ai_generated"))
        return {"title": f"Investigation report {inv.code}", "entity_id": inv.code, "contains_ai_text": ai, "is_synthetic": inv.is_synthetic,
                "sections": {
                    "executive_summary": {"text": s.get("headline", ""), "narrative": s.get("narrative"), "narrative_label": "AI-generated draft" if ai else "Template summary from structured findings"},
                    "geographic_context": {"area": areas.get(inv.geographic_area_id), "neighbours": [n["name"] for n in (inv.state_snapshot or {}).get("geographic_context", {}).get("neighbours", [])]},
                    "reporting_period": {"start": inv.time_start, "end": inv.time_end},
                    "evidence": [{"code": e.code, "claim": e.claim, "source": e.source_label, "classification": e.classification, "synthetic": e.is_synthetic} for e in inv.evidence],
                    "statistical_results": s.get("fusion", {}),
                    "hypotheses": [{"code": h.code, "title": h.title, "status": h.status, "assessment": h.assessment, "supporting": h.supporting_evidence_codes,
                                    "contradicting": h.contradicting_evidence_codes, "missing": h.missing_evidence} for h in inv.hypotheses],
                    "alternative_explanations": [h.title for h in inv.hypotheses if h.code != "H1"],
                    "missing_information": s.get("missing_information", []), "verification": s.get("verification", {}),
                    "limitations": LIMITATIONS + (["All underlying data are simulated."] if inv.is_synthetic else []),
                    "human_review": {"status": inv.status, "final_decision": inv.final_decision, "history": [h for h in inv.history or [] if h["event"].startswith("review")]},
                    "data_sources": _attribution(db, {e.source_id for e in inv.evidence if e.source_id}),
                }}
    if report_type == "signal":
        sig = db.query(SignalDetection).filter(SignalDetection.organization_id == org_id, SignalDetection.code == entity_id).one_or_none()
        if sig is None:
            raise NotFound("Signal")
        return {"title": f"Signal analysis {sig.code}", "entity_id": sig.code, "contains_ai_text": False, "is_synthetic": sig.is_synthetic,
                "sections": {"executive_summary": {"text": f"{sig.observation_type} anomaly in {areas.get(sig.geographic_area_id)}: robust z {sig.score:.2f}, observed {sig.observed_value} vs expected {sig.baseline_value}."},
                             "reporting_period": {"start": sig.window_start, "end": sig.window_end}, "statistical_results": sig.model_output,
                             "uncertainty": sig.uncertainty, "review_status": sig.status, "limitations": LIMITATIONS, "data_sources": _attribution(db, {sig.source_id})}}
    if report_type == "sampling":
        p = db.query(SamplingPlan).filter(SamplingPlan.organization_id == org_id, SamplingPlan.code == entity_id).one_or_none()
        if p is None:
            raise NotFound("Sampling plan")
        return {"title": f"Sampling recommendation {p.code}", "entity_id": p.code, "contains_ai_text": False, "is_synthetic": p.is_synthetic,
                "sections": {"executive_summary": {"text": f"{sum(1 for c in p.candidates if c.selected)} site(s) selected; cost {p.total_cost:g} of budget {p.budget:g}; expected information gain {p.total_information_gain:.3f} nats."},
                             "candidates": [{"rank": c.rank, "selected": c.selected, "gain": c.expected_information_gain, "cost": c.cost, "reason": c.reason, "limitations": c.limitations} for c in p.candidates],
                             "statistical_results": p.diagnostics, "human_review": {"status": p.status}, "limitations": LIMITATIONS + ["Assay sensitivity and specificity are assumed defaults."]}}
    if report_type == "data_quality":
        days = int(params.get("days", 90))
        since = datetime.now(UTC) - timedelta(days=days)
        runs = db.query(IngestionRun).filter(IngestionRun.organization_id == org_id, IngestionRun.created_at >= since, IngestionRun.status != "PREVIEW").all()
        qa = {q.ingestion_run_id: q for q in db.query(QualityAssessment).filter(QualityAssessment.ingestion_run_id.in_([r.id for r in runs]))}
        srcs = dict(db.query(DataSource.id, DataSource.name).filter_by(organization_id=org_id))
        rows = [{"run": str(r.id), "source": srcs.get(r.data_source_id), "status": r.status, "received": r.records_received, "accepted": r.records_accepted,
                 "rejected": r.records_rejected, "quality": qa[r.id].quality_status if r.id in qa else None, "checks": qa[r.id].counts if r.id in qa else {}} for r in runs]
        return {"title": f"Data-quality report (last {days} days)", "entity_id": None, "contains_ai_text": False, "is_synthetic": False,
                "sections": {"executive_summary": {"text": f"{len(runs)} ingestion runs; {sum(1 for r in rows if r['quality'] not in ('PASSED', None))} need review."},
                             "reporting_period": {"start": since, "end": datetime.now(UTC)}, "runs": rows, "limitations": LIMITATIONS}}
    if report_type == "model_evaluation":
        exp = db.query(ResearchExperiment).filter(ResearchExperiment.organization_id == org_id, ResearchExperiment.code == entity_id).one_or_none()
        if exp is None:
            raise NotFound("Experiment")
        return {"title": f"Model evaluation {exp.code}: {exp.name}", "entity_id": exp.code, "contains_ai_text": False, "is_synthetic": True,
                "sections": {"executive_summary": {"text": f"{exp.experiment_type} experiment on benchmark {exp.benchmark_version}; config hash {exp.config_hash[:12]}."},
                             "configuration": exp.config, "results": [{"model": r.model_name, "split": r.split, "metrics": r.metrics} for r in exp.results],
                             "limitations": ["Benchmark is synthetic; real-world performance may differ."] + LIMITATIONS}}
    # surveillance_summary
    days = int(params.get("days", 28))
    q = db.query(Obs).filter(Obs.organization_id == org_id, Obs.is_retracted.is_(False))
    latest = q.with_entities(func.max(Obs.observed_at)).scalar() or datetime.now(UTC)
    since = latest - timedelta(days=days)
    area = params.get("geography_id")
    if area:
        q = q.filter(Obs.geographic_area_id.like(f"{area}%"))
    counts = dict(q.filter(Obs.observed_at >= since).with_entities(Obs.observation_type, func.count()).group_by(Obs.observation_type).all())
    sigs = db.query(SignalDetection).filter(SignalDetection.organization_id == org_id, SignalDetection.window_end >= since).all()
    synthetic = q.filter(Obs.is_synthetic.is_(True), Obs.observed_at >= since).count() > 0
    return {"title": f"Surveillance summary ({since.date()} to {latest.date()})", "entity_id": None, "contains_ai_text": False, "is_synthetic": synthetic,
            "sections": {"executive_summary": {"text": f"{sum(counts.values())} observations; {len(sigs)} signal(s) in the period."},
                         "geographic_context": {"area": areas.get(area) if area else "All areas"}, "reporting_period": {"start": since, "end": latest},
                         "observations_by_type": counts,
                         "signals": [{"code": s.code, "type": s.observation_type, "area": areas.get(s.geographic_area_id), "z": round(s.score, 2), "status": s.status} for s in sigs],
                         "limitations": LIMITATIONS + (["Includes simulated data."] if synthetic else []),
                         "data_sources": _attribution(db, {s.source_id for s in sigs})}}


def create_report(db: Session, org_id, report_type, entity_id, params, user_id) -> Report:
    content = build(db, org_id, report_type, entity_id, params)
    r = Report(code=next_code(db, "RPT", Report, org_id), organization_id=org_id, report_type=report_type, title=content["title"],
               entity_id=content.get("entity_id"), status="DRAFT", content=json.loads(json.dumps(content, default=str)),
               contains_ai_text=content.get("contains_ai_text", False), created_by=user_id)
    db.add(r)
    db.flush()
    return r


def to_csv(r: Report) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["report", r.code, r.title, r.status])
    for name, sec in (r.content.get("sections") or {}).items():
        if isinstance(sec, list):
            for row in sec:
                w.writerow([name] + ([f"{k}={v}" for k, v in row.items()] if isinstance(row, dict) else [row]))
        elif isinstance(sec, dict):
            for k, v in sec.items():
                w.writerow([name, k, json.dumps(v, default=str) if isinstance(v, (dict, list)) else v])
        else:
            w.writerow([name, sec])
    return buf.getvalue()


def to_pdf(r: Report) -> bytes:
    from fpdf import FPDF

    def clean(t) -> str:
        return str(t).encode("latin-1", "replace").decode("latin-1")

    from fpdf.enums import WrapMode, XPos, YPos

    pdf = FPDF()

    def line(h, text):
        pdf.multi_cell(0, h, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT, wrapmode=WrapMode.CHAR)

    pdf.set_auto_page_break(True, 15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 15)
    line(8, clean(r.title))
    pdf.set_font("Helvetica", "", 9)
    status = "APPROVED by human reviewer" if r.status == "APPROVED" else "DRAFT - not approved"
    line(5, clean(f"{r.code} | {status} | generated {r.created_at:%Y-%m-%d %H:%M} UTC"))
    if r.content.get("is_synthetic"):
        pdf.set_text_color(122, 94, 168)
        line(5, "CONTAINS SIMULATED DATA - not real surveillance.")
        pdf.set_text_color(0, 0, 0)
    if r.contains_ai_text:
        line(5, "Contains AI-generated draft text; verify against cited evidence.")
    pdf.ln(2)
    for name, sec in (r.content.get("sections") or {}).items():
        pdf.set_font("Helvetica", "B", 11)
        line(7, clean(name.replace("_", " ").title()))
        pdf.set_font("Helvetica", "", 9)
        items = sec if isinstance(sec, list) else ([sec] if not isinstance(sec, dict) else [f"{k}: {json.dumps(v, default=str) if isinstance(v, (dict, list)) else v}" for k, v in sec.items()])
        for it in items[:80]:
            text = "; ".join(f"{k}: {v}" for k, v in it.items()) if isinstance(it, dict) else str(it)
            line(5, clean("- " + text[:1500]))
        pdf.ln(1)
    return bytes(pdf.output())
