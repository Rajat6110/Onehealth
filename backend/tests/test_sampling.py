import math

from app.ingestion.connectors.synthetic import ScenarioConfig
from app.models import Organization, SurveillanceSite
from app.sampling.engine import OptimizationRequest, entropy, expected_posterior_entropy, optimize
from app.services.detection import run_detection
from app.services.sources import load_synthetic

REGION = ["SYN-D01", "SYN-D02", "SYN-D03", "SYN-D04", "SYN-D05", "SYN-D06"]


def test_information_gain_math():
    p = 0.5
    assert math.isclose(expected_posterior_entropy(p, []), entropy(p))
    perfect = expected_posterior_entropy(p, [(1.0, 1.0)])
    noisy = expected_posterior_entropy(p, [(0.7, 0.7)])
    assert perfect < 1e-6 < noisy < entropy(p)
    assert expected_posterior_entropy(p, [(0.8, 0.9), (0.8, 0.9)]) < expected_posterior_entropy(p, [(0.8, 0.9)])  # more tests help
    assert entropy(0.5) > entropy(0.1)  # uncertain areas offer more to learn


def _org(db):
    org = db.query(Organization).filter_by(slug="demo-public-health-lab").one()
    load_synthetic(db, org.id, ScenarioConfig(seed=42))
    run_detection(db, org.id)
    return org


def test_optimizer_respects_constraints_and_only_uses_registered_candidates(db):
    org = _org(db)
    res = optimize(db, org.id, OptimizationRequest(region_area_ids=REGION, budget=5.0, max_sites=2))
    sel = res["selected"]
    assert 1 <= len(sel) <= 2 and sum(s.sampling_cost for s in sel) <= 5.0
    assert all(s.is_candidate for s in sel)
    registered = {s.id for s in db.query(SurveillanceSite).filter_by(organization_id=org.id, is_candidate=True)}
    assert {s.id for s in sel} <= registered
    # uncertain areas near the planted event are preferred over quiet ones
    assert any(s.geographic_area_id in ("SYN-D02", "SYN-D04", "SYN-D05") for s in sel)


def test_required_area_and_exclusions_and_ortools(db):
    org = _org(db)
    excl = [str(s.id) for s in db.query(SurveillanceSite).filter_by(organization_id=org.id, is_candidate=True, geographic_area_id="SYN-D02")]
    res = optimize(db, org.id, OptimizationRequest(region_area_ids=REGION, budget=8, max_sites=3, excluded_site_ids=excl, required_area_ids=["SYN-D06"]))
    assert all(str(s.id) not in excl for s in res["selected"])
    assert any(s.geographic_area_id == "SYN-D06" for s in res["selected"]) and not res["unmet_required_areas"]
    ort = optimize(db, org.id, OptimizationRequest(region_area_ids=REGION, budget=8, max_sites=3, method="ortools"))
    assert ort["selected"] and sum(s.sampling_cost for s in ort["selected"]) <= 8


def test_sampling_api_and_approval(client, analyst_headers, reviewer_headers, db):
    _org(db)
    r = client.post("/api/v1/sampling/optimize", headers=analyst_headers, json={"region_area_ids": REGION, "budget": 6, "max_sites": 3})
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["status"] == "PENDING_APPROVAL" and plan["candidates"]
    chosen = [c for c in plan["candidates"] if c["selected"]]
    assert chosen and all(c["reason"] and c["limitations"] for c in chosen)
    assert plan["diagnostics"]["alternatives"]
    assert client.post(f"/api/v1/sampling/{plan['code']}/decision", headers=analyst_headers, json={"decision": "APPROVED"}).status_code == 403
    ok = client.post(f"/api/v1/sampling/{plan['code']}/decision", headers=reviewer_headers, json={"decision": "APPROVED", "note": "go"})
    assert ok.json()["status"] == "APPROVED" and ok.json()["approvals"][0]["decision"] == "APPROVED"
    bad = client.post("/api/v1/sampling/optimize", headers=analyst_headers, json={"region_area_ids": ["NOPE"]})
    assert bad.status_code == 400
