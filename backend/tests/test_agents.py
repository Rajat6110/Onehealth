"""Phase 4: multi-agent investigation end to end, routing, failure isolation, verification and review."""
from unittest import mock

import httpx

from app.agents.llm.providers import LLMClient, LLMResult
from app.ingestion.connectors.synthetic import ScenarioConfig
from app.investigations.service import create_from_signal, review, run_investigation
from app.models import AgentFinding, AgentRun, EvidenceItem, Organization, SignalDetection, User
from app.services.detection import run_detection
from app.services.sources import load_synthetic


def _setup(db):
    org = db.query(Organization).filter_by(slug="demo-public-health-lab").one()
    load_synthetic(db, org.id, ScenarioConfig(seed=42))
    run_detection(db, org.id)
    return org


def _signal(db, area, stream):
    return db.query(SignalDetection).filter_by(geographic_area_id=area, observation_type=stream).first()


def test_multi_source_investigation_end_to_end(db):
    org = _setup(db)
    inv = create_from_signal(db, org.id, str(_signal(db, "SYN-D02", "wastewater").id))
    db.commit()
    inv = run_investigation(db, inv)
    assert inv.status == "AWAITING_REVIEW" and inv.requires_human_review
    runs = db.query(AgentRun).filter_by(investigation_id=inv.id).all()
    names = {r.agent_name for r in runs}
    assert {"coordinator", "environmental", "clinical", "genomic", "geospatial", "epidemiology", "verification"} <= names
    assert all(r.status == "SUCCEEDED" for r in runs)
    assert all(r.provider in ("deterministic", "offline") for r in runs)
    codes = {e.code for e in db.query(EvidenceItem).filter_by(investigation_id=inv.id)}
    findings = db.query(AgentFinding).filter_by(investigation_id=inv.id).all()
    assert findings and all(f.evidence_codes and set(f.evidence_codes) <= codes for f in findings)
    h = {x.code: x for x in inv.hypotheses}
    assert h["H1"].status == "SUPPORTED" and h["H2"].status == "CONTRADICTED" and h["H4"].status == "CONTRADICTED"
    assert len(inv.hypotheses) >= 4  # competing explanations are always presented
    assert inv.summary["is_synthetic"] and "not outbreak confirmation" in inv.summary["disclaimer"]
    assert inv.summary["sampling_recommendations"]  # adaptive sampling ran
    assert inv.model_versions["detector"] == "ensemble@1.0"
    assert all(e.is_synthetic for e in db.query(EvidenceItem).filter_by(investigation_id=inv.id) if e.observation_ids)


def test_false_positive_is_attributed_to_measurement_error(db):
    org = _setup(db)
    inv = create_from_signal(db, org.id, str(_signal(db, "SYN-D05", "environmental").id))
    db.commit()
    inv = run_investigation(db, inv)
    h = {x.code: x for x in inv.hypotheses}
    assert h["H4"].status == "SUPPORTED"
    assert h["H1"].status in ("CONTRADICTED", "UNRESOLVED")


def test_conditional_routing_for_animal_only_signal(db):
    org = _setup(db)
    inv = create_from_signal(db, org.id, str(_signal(db, "SYN-D04", "animal").id))
    db.commit()
    inv = run_investigation(db, inv)
    names = {r.agent_name for r in db.query(AgentRun).filter_by(investigation_id=inv.id)}
    assert "animal_health" in names and "clinical" not in names and "genomic" not in names
    assert {s["agent"] for s in inv.summary["skipped_agents"]} >= {"clinical", "genomic"}


def test_agent_failure_is_isolated(db):
    org = _setup(db)
    inv = create_from_signal(db, org.id, str(_signal(db, "SYN-D02", "wastewater").id))
    db.commit()
    with mock.patch("app.agents.graph.workflow.SPECIALISTS", {**__import__("app.agents.graph.workflow", fromlist=["SPECIALISTS"]).SPECIALISTS,
                                                                "genomic": lambda env, state: (_ for _ in ()).throw(RuntimeError("boom"))}):
        inv = run_investigation(db, inv)
    assert inv.status == "AWAITING_REVIEW"
    failed = db.query(AgentRun).filter_by(investigation_id=inv.id, agent_name="genomic").one()
    assert failed.status == "FAILED" and "boom" in failed.errors[0]["detail"]
    assert "genomic" in inv.summary["failed_agents"]


class _OverclaimingProvider:
    name, model = "fake", "fake-1"

    def summarize(self, system, payload):
        return LLMResult(text="Outbreak confirmed in the district, caused by transmission from farms [EV-999]. 12345 cases.", provider="fake", model="fake-1", tokens=42)


def test_llm_output_is_constrained_and_verified(db):
    org = _setup(db)
    inv = create_from_signal(db, org.id, str(_signal(db, "SYN-D02", "wastewater").id))
    db.commit()
    client = LLMClient()
    client.primary = _OverclaimingProvider()
    inv = run_investigation(db, inv, llm=client)
    runs = db.query(AgentRun).filter_by(investigation_id=inv.id).all()
    assert any(e["type"] == "llm_cited_unknown_evidence" for r in runs for e in (r.errors or []))
    assert all(f.llm_summary is None for f in db.query(AgentFinding).filter_by(investigation_id=inv.id))
    assert inv.summary["narrative"] is None  # narrative citing unknown evidence is discarded


def test_llm_fallback_to_offline_on_provider_error(db):
    class Failing:
        name, model = "gemini", "x"

        def summarize(self, system, payload):
            raise httpx.ConnectError("no network")

    c = LLMClient()
    c.primary = Failing()
    c.max_retries = 0
    res = c.summarize("s", {"kind": "agent", "agent_label": "A", "findings": [], "missing": []})
    assert res.provider == "offline" and res.fell_back and "ConnectError" in res.error


def test_review_workflow_and_api(client, analyst_headers, reviewer_headers, viewer_headers, db):
    _setup(db)
    sig = _signal(db, "SYN-D02", "clinical")
    r = client.post("/api/v1/investigations", headers=analyst_headers, json={"signal_id": sig.code, "run_agents": True})
    assert r.status_code == 201, r.text
    code = r.json()["code"]
    assert r.json()["run"]["result"]["status"] == "AWAITING_REVIEW"
    dup = client.post("/api/v1/investigations", headers=analyst_headers, json={"signal_id": sig.code})
    assert dup.status_code == 409
    d = client.get(f"/api/v1/investigations/{code}", headers=viewer_headers).json()
    assert d["evidence"] and d["hypotheses"] and d["agent_runs"] and d["findings"]
    run_id = d["agent_runs"][0]["id"]
    rd = client.get(f"/api/v1/agents/runs/{run_id}", headers=viewer_headers).json()
    assert "tool_calls" in rd and "output" in rd
    ov = client.get("/api/v1/agents", headers=viewer_headers).json()
    assert ov["llm_provider"] == "offline" and ov["graph"]["nodes"]
    assert client.post(f"/api/v1/investigations/{code}/review", headers=analyst_headers, json={"action": "approve_summary"}).status_code == 403
    assert client.post(f"/api/v1/investigations/{code}/review", headers=reviewer_headers, json={"action": "close"}).status_code == 400  # note required
    ok = client.post(f"/api/v1/investigations/{code}/review", headers=reviewer_headers, json={"action": "approve_summary", "note": "Consistent"})
    assert ok.json()["status"] == "SUMMARY_APPROVED"
    closed = client.post(f"/api/v1/investigations/{code}/review", headers=reviewer_headers, json={"action": "close", "note": "Monitoring continues"})
    assert closed.json()["status"] == "CLOSED"
    again = client.post(f"/api/v1/investigations/{code}/review", headers=reviewer_headers, json={"action": "approve_summary"})
    assert again.status_code == 409
    _ = review, User
