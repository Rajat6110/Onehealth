"""Section-20 scenario through the public API: CSV wastewater import → validation → detection → signal →
investigation → agents → hypotheses → verification → sampling → human approval → report."""
import math
from datetime import date, timedelta


def _csv() -> bytes:
    rows = ["record_id,date,pathogen,geography,site_code,site_name,latitude,longitude,concentration,unit,sample_type,normalization_method,population_served"]
    start = date(2025, 1, 4)
    for w in range(70):
        d = start + timedelta(weeks=w)
        base = 100000 * (1 + 0.25 * math.sin(2 * math.pi * w / 52)) * (1 + 0.04 * ((w * 7919) % 11 - 5) / 5)
        if w >= 64:
            base *= 3.5 + 0.5 * (w - 64)  # a sustained rise in the last six weeks
        rows.append(f"E2E-{w},{d.isoformat()},SARS-CoV-2,SYN-D02,E2E-WWTP,End-to-end plant (synthetic),21.35,79.18,{base:.0f},copies/L,"
                    "raw_influent_24h_composite,none,390000")
    return ("\n".join(rows) + "\n").encode()


def test_section_20_workflow(client, analyst_headers, reviewer_headers):
    sources = client.get("/api/v1/sources", headers=analyst_headers).json()
    sid = next(s["id"] for s in sources if s["key"] == "user_upload")
    content = _csv()
    p = client.post("/api/v1/ingestion/uploads/preview", headers=analyst_headers, data={"source_id": sid, "kind": "wastewater", "is_synthetic": "true"},
                    files={"file": ("wastewater.csv", content)})
    assert p.status_code == 200, p.text
    prev = p.json()
    assert prev["row_count"] == 70 and prev["validation"]["accepted"] == 70
    run = client.post(f"/api/v1/ingestion/uploads/{prev['preview_id']}/confirm", headers=analyst_headers, files={"file": ("wastewater.csv", content)})
    assert run.status_code == 200, run.text
    assert run.json()["records_accepted"] == 70

    det = client.post("/api/v1/signals/detect", headers=analyst_headers)
    assert det.status_code in (200, 202), det.text
    signals = client.get("/api/v1/signals", headers=analyst_headers, params={"page_size": 50}).json()["items"]
    ww = [s for s in signals if s["observation_type"] == "wastewater"]
    assert ww, "the sustained rise should produce a wastewater signal"
    assert all(s["is_synthetic"] for s in ww)
    sig = max(ww, key=lambda s: s["score"] or 0)

    inv = client.post("/api/v1/investigations", headers=analyst_headers, json={"signal_id": sig["code"], "run_agents": True})
    assert inv.status_code == 201, inv.text
    code = inv.json()["code"]
    d = client.get(f"/api/v1/investigations/{code}", headers=analyst_headers).json()
    assert d["status"] == "AWAITING_REVIEW", d["status"]
    assert d["agent_runs"] and any(r["agent_name"] == "verification" for r in d["agent_runs"])
    hyps = client.get(f"/api/v1/investigations/{code}/hypotheses", headers=analyst_headers).json()
    assert len(hyps) >= 3 and {"SUPPORTED", "CONTRADICTED", "UNRESOLVED"} >= {h["status"] for h in hyps}
    evidence = client.get(f"/api/v1/investigations/{code}/evidence", headers=analyst_headers).json()
    assert evidence and all(e["is_synthetic"] for e in evidence)
    cited = {c for h in hyps for c in h["supporting_evidence_codes"] + h["contradicting_evidence_codes"]}
    assert cited <= {e["code"] for e in evidence}  # every citation points at stored evidence

    plan = client.post("/api/v1/sampling/optimize", headers=analyst_headers,
                       json={"region_area_ids": ["SYN-D01", "SYN-D02", "SYN-D03"], "budget": 6, "max_sites": 2, "investigation_id": code})
    assert plan.status_code in (200, 201), plan.text
    pl = plan.json()
    assert pl["status"] in ("PENDING_APPROVAL", "PROPOSED", "DRAFT")
    dec = client.post(f"/api/v1/sampling/{pl['id']}/decision", headers=reviewer_headers, json={"decision": "APPROVED", "note": "Proceed."})
    assert dec.status_code == 200, dec.text
    assert dec.json()["status"] == "APPROVED"

    assert client.post(f"/api/v1/investigations/{code}/review", headers=analyst_headers, json={"action": "approve_summary"}).status_code == 403
    rv = client.post(f"/api/v1/investigations/{code}/review", headers=reviewer_headers, json={"action": "approve_summary", "note": "Evidence reviewed."})
    assert rv.status_code == 200, rv.text
    assert rv.json()["status"] == "SUMMARY_APPROVED"

    rep = client.post("/api/v1/reports", headers=analyst_headers, json={"report_type": "investigation", "entity_id": code})
    assert rep.status_code == 201, rep.text
    r = rep.json()
    assert r["is_synthetic"] is True
    pdf = client.get(f"/api/v1/reports/{r['code']}/export", headers=analyst_headers, params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    ok = client.post(f"/api/v1/reports/{r['code']}/approve", headers=reviewer_headers)
    assert ok.status_code == 200 and ok.json()["status"] == "APPROVED"


def test_sampling_rejects_unknown_investigation(client, analyst_headers):
    r = client.post("/api/v1/sampling/optimize", headers=analyst_headers, json={"region_area_ids": ["SYN-D01"], "investigation_id": "INV-1999-9999"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
