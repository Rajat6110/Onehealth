from app.ingestion.connectors.synthetic import ScenarioConfig
from app.investigations.service import create_from_signal, run_investigation
from app.models import Organization, SignalDetection
from app.services.detection import run_detection
from app.services.sources import load_synthetic


def _prep(db):
    org = db.query(Organization).filter_by(slug="demo-public-health-lab").one()
    load_synthetic(db, org.id, ScenarioConfig(seed=42))
    run_detection(db, org.id)
    sig = db.query(SignalDetection).filter_by(geographic_area_id="SYN-D02", observation_type="wastewater").first()
    inv = create_from_signal(db, org.id, str(sig.id))
    db.commit()
    return run_investigation(db, inv)


def test_dashboard_metrics_come_from_data(client, viewer_headers, db):
    empty = client.get("/api/v1/dashboard/summary", headers=viewer_headers).json()
    assert empty["metrics"]["observations_ingested"]["value"] == 0
    _prep(db)
    s = client.get("/api/v1/dashboard/summary", headers=viewer_headers).json()
    m = s["metrics"]
    assert m["observations_ingested"]["value"] == m["observations_ingested"]["synthetic"] > 0
    assert m["signals_requiring_review"]["value"] >= 1 and m["active_investigations"]["value"] == 1
    assert m["pending_sampling_recommendations"]["value"] == 1 and s["has_synthetic_data"] and not s["has_real_data"]
    act = client.get("/api/v1/dashboard/activity", headers=viewer_headers).json()
    assert {"ingestion", "signal", "investigation", "agents"} <= {a["kind"] for a in act}


def test_reports_generate_export_approve(client, analyst_headers, reviewer_headers, db):
    inv = _prep(db)
    r = client.post("/api/v1/reports", headers=analyst_headers, json={"report_type": "investigation", "entity_id": inv.code})
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["status"] == "DRAFT" and rep["is_synthetic"] and rep["content"]["sections"]["hypotheses"]
    pdf = client.get(f"/api/v1/reports/{rep['code']}/export?format=pdf", headers=analyst_headers)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    assert "draft" in pdf.headers["content-disposition"]
    csv_ = client.get(f"/api/v1/reports/{rep['code']}/export?format=csv", headers=analyst_headers)
    assert "hypotheses" in csv_.text
    assert client.post(f"/api/v1/reports/{rep['code']}/approve", headers=analyst_headers).status_code == 403
    ok = client.post(f"/api/v1/reports/{rep['code']}/approve", headers=reviewer_headers).json()
    assert ok["status"] == "APPROVED" and ok["approved_by"] == "Demo Reviewer"
    for t, e in (("surveillance_summary", None), ("data_quality", None), ("signal", "SIG-2026-0001")):
        assert client.post("/api/v1/reports", headers=analyst_headers, json={"report_type": t, "entity_id": e}).status_code in (201, 404)


def test_alert_actions(client, analyst_headers, viewer_headers, db):
    _prep(db)
    alerts = client.get("/api/v1/alerts?status=NEW", headers=viewer_headers).json()
    assert alerts["total"] > 0 and "new_signal" in alerts["counts"]
    aid = alerts["items"][0]["id"]
    assert client.post(f"/api/v1/alerts/{aid}", headers=viewer_headers, json={"action": "read"}).json()["status"] == "READ"
    assert client.post(f"/api/v1/alerts/{aid}", headers=viewer_headers, json={"action": "dismiss"}).status_code == 403
    n = client.post(f"/api/v1/alerts/{aid}", headers=analyst_headers, json={"action": "note", "note": "Looked at it"}).json()
    assert n["notes"][0]["text"] == "Looked at it"
    assert client.post("/api/v1/alerts/read-all", headers=viewer_headers).json()["updated"] >= 1
