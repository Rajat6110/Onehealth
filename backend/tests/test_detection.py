import numpy as np

from app.ingestion.connectors.synthetic import ScenarioConfig, generate
from app.ml.anomaly_detection.detectors import DetectorConfig, flagged_runs, score_series
from app.ml.forecasting.models import FORECASTERS, backtest
from app.ml.fusion.bayes import EvidenceLR, fuse, z_to_lr
from app.services.detection import run_detection
from app.services.sources import load_synthetic


def seasonal(n=104, seed=0, amp=0.5):
    rng = np.random.default_rng(seed)
    t = np.arange(n)
    return 100 * (1 + amp * np.cos(2 * np.pi * t / 52)) * rng.lognormal(0, 0.1, n)


def test_seasonal_variation_is_not_flagged():
    y = seasonal()
    sc = score_series(y, start=60)
    assert sc.flags[60:].sum() == 0  # a normal winter peak is not an anomaly


def test_injected_step_is_detected():
    y = seasonal(seed=1)
    y[96:] *= 3
    sc = score_series(y, start=90)
    runs = flagged_runs(sc.flags, 90)
    assert runs and runs[0][0] in (96, 97)


def test_single_spike_has_persistence_one():
    y = seasonal(seed=2)
    y[100] *= 8
    sc = score_series(y, start=92)
    runs = flagged_runs(sc.flags, 92)
    assert runs == [(100, 100)]


def test_missing_values_do_not_crash_and_are_not_zero():
    y = seasonal(seed=3)
    y[[50, 51, 52, 80]] = np.nan
    sc = score_series(y, start=60)
    assert np.isnan(sc.z[80]) and not sc.flags[80]


def test_online_scores_do_not_use_future_data():
    y = seasonal(seed=4)
    full = score_series(y, start=60)
    trunc = score_series(y[:80], start=60)
    assert np.allclose(full.z[60:80], trunc.z[60:80], equal_nan=True)


def test_sparse_counts_use_poisson_tail():
    rng = np.random.default_rng(5)
    y = rng.poisson(0.5, 104).astype(float)
    sc = score_series(y, start=80)
    assert "SPARSE_COUNTS_POISSON_TAIL" in sc.notes
    assert sc.flags[80:].sum() <= 1


def test_fusion_does_not_double_count_dependent_sources():
    a = EvidenceLR("EV-1", 10, "cdc_nwss", 1.0)
    b = EvidenceLR("EV-2", 10, "cdc_nwss", 1.0)
    c = EvidenceLR("EV-3", 10, "hospital", 1.0)
    dep = fuse(0.05, [a, b])
    indep = fuse(0.05, [a, c])
    assert dep["posterior"] < indep["posterior"]
    assert dep["contributions"][0]["ignored_as_dependent"] == ["EV-2"]
    assert z_to_lr(0) < z_to_lr(6) <= 20


def test_forecasters_backtest():
    y = seasonal(seed=6)
    for m in FORECASTERS:
        res = backtest(y, m, origins=6)
        assert res["n"] > 0 and res["mae"] is not None and 0 <= res["coverage80"] <= 1


def test_detection_finds_planted_events_and_stores_signals(db):
    from app.models import Organization, SignalDetection

    org = db.query(Organization).filter_by(slug="demo-public-health-lab").one()
    load_synthetic(db, org.id, ScenarioConfig(seed=42))
    res = run_detection(db, org.id)
    assert res["signals_created"] >= 4
    sigs = db.query(SignalDetection).filter_by(organization_id=org.id).all()
    keys = {(s.geographic_area_id, s.observation_type) for s in sigs}
    assert ("SYN-D02", "wastewater") in keys and ("SYN-D02", "clinical") in keys
    env = [s for s in sigs if s.geographic_area_id == "SYN-D05" and s.observation_type == "environmental"]
    assert env and env[0].model_output["persistence_weeks"] == 1  # the planted false positive is a one-week spike
    ww = next(s for s in sigs if (s.geographic_area_id, s.observation_type) == ("SYN-D02", "wastewater"))
    assert set(ww.uncertainty) == {"anomaly_strength", "data_quality", "model_uncertainty", "source_reliability", "geographic_uncertainty", "evidence_completeness"}
    assert all(s.is_synthetic for s in sigs)
    again = run_detection(db, org.id)
    assert again["signals_created"] == 0  # idempotent: existing signals are updated, not duplicated


def test_signal_api_detail_and_review(client, analyst_headers, viewer_headers):
    client.post("/api/v1/ingestion/synthetic", headers=analyst_headers, json={})
    assert client.post("/api/v1/signals/detect", headers=viewer_headers).status_code == 403
    r = client.post("/api/v1/signals/detect", headers=analyst_headers)
    assert r.json()["result"]["signals_created"] >= 4
    lst = client.get("/api/v1/signals?observation_type=wastewater&sort=score", headers=analyst_headers).json()
    top = lst["items"][0]
    d = client.get(f"/api/v1/signals/{top['code']}", headers=analyst_headers).json()
    assert d["series"] and any(p["flagged"] for p in d["series"]) and d["forecast"]["points"]
    assert d["model"]["name"] == "ensemble" and d["related_signals"]
    assert "causal" in d["related_note"]
    rv = client.post(f"/api/v1/signals/{top['code']}/review", headers=analyst_headers, json={"status": "UNDER_REVIEW", "note": "checking"})
    assert rv.json()["status"] == "UNDER_REVIEW"
    _ = ScenarioConfig, generate, DetectorConfig
