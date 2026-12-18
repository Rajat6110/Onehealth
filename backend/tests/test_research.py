import numpy as np

from app.ml.evaluation.benchmark import BENCHMARK_VERSION, instances, series_with_labels
from app.ml.evaluation.metrics import brier, detection_metrics, ece, lead_times


def test_metric_calculations():
    m = detection_metrics(np.array([1, 1, 0, 0, 1]), np.array([1, 0, 1, 0, 1]), np.array([0.9, 0.2, 0.7, 0.1, 0.8]), n_site_weeks=5)
    assert m["tp"] == 2 and m["fp"] == 1 and m["fn"] == 1 and m["tn"] == 1
    assert abs(m["precision"] - 2 / 3) < 1e-3 and abs(m["recall"] - 2 / 3) < 1e-3 and "pr_auc" in m
    assert lead_times([(2, 5)], np.array([0, 0, 0, 1, 1, 0])) == [1]
    assert lead_times([(2, 5)], np.zeros(6)) == [None]
    assert brier([1, 0], [1.0, 0.0]) == 0
    e, diagram = ece([1, 0, 1, 0], [0.9, 0.1, 0.8, 0.2])
    assert 0 <= e <= 1 and diagram


def test_benchmark_is_versioned_and_reproducible():
    a = instances(n_per_category=1)
    b = instances(n_per_category=1)
    assert [i.instance_id for i in a] == [i.instance_id for i in b] and all(i.instance_id.startswith(BENCHMARK_VERSION) for i in a)
    s1 = series_with_labels(a[2])
    s2 = series_with_labels(b[2])
    k = next(iter(s1))
    assert np.allclose(s1[k]["values"], s2[k]["values"], equal_nan=True)
    normal = series_with_labels(next(i for i in a if i.category == "normal_baseline"))
    assert all(v["labels"].sum() == 0 for v in normal.values())
    fc = series_with_labels(next(i for i in a if i.category == "false_correlation"))
    assert all(v["labels"].sum() == 0 for v in fc.values())  # artefacts are negatives


def test_detection_experiment_has_no_test_leakage(monkeypatch):
    from app.ml.evaluation import detection_experiment as de

    seen = {}
    orig = de.detection_metrics

    def spy(y, p, *a, **k):
        seen.setdefault("calls", 0)
        seen["calls"] += 1
        return orig(y, p, *a, **k)

    monkeypatch.setattr(de, "instances", lambda n_per_category, base_seed: [i for i in instances(1, base_seed) if i.category in ("multi_source_correlated", "normal_baseline")])
    monkeypatch.setattr(de, "detection_metrics", spy)
    out = de.run({"n_per_category": 1, "chronological_split": 0.7})
    assert out["n_train_rows"] < out["n_rows"]
    models = {r["model"] for r in out["results"]}
    assert {"robust_z", "ewma", "cusum", "ensemble", "xgboost", "bayesian_multisource", "graph_neighbour", "seasonal_baseline", "isolation_forest"} <= models
    assert {r["split"] for r in out["results"]} == {"chronological_test", "geographic_holdout"}


def test_experiment_api_and_promotion_requires_evaluation(client, analyst_headers, admin_headers, db):
    r = client.post("/api/v1/research/experiments", headers=admin_headers, json={"experiment_type": "forecasting", "name": "Forecast baselines", "config": {"origins": 4}})
    assert r.status_code == 201, r.text
    exp = r.json()["experiment"]
    d = client.get(f"/api/v1/research/experiments/{exp['code']}", headers=analyst_headers).json()
    assert d["status"] == "SUCCEEDED" and d["results"] and len(d["config_hash"]) == 64
    same = client.post("/api/v1/research/experiments", headers=admin_headers, json={"experiment_type": "forecasting", "name": "Again", "config": {"origins": 4}}).json()
    assert same["experiment"]["config_hash"] == exp["config_hash"]  # identical config → identical hash
    models = client.get("/api/v1/research/models", headers=analyst_headers).json()
    xgb = next(m for m in models if m["name"] == "xgboost" and m["model_type"] == "forecaster")
    assert xgb["status"] == "EXPERIMENTAL"  # never promoted automatically
    robust = next(m for m in models if m["name"] == "robust_z")
    bad = client.post(f"/api/v1/research/models/{robust['id']}/status", headers=admin_headers, json={"status": "PRODUCTION", "justification_experiment": exp["code"], "note": "try it"})
    assert bad.status_code == 409
    ok = client.post(f"/api/v1/research/models/{xgb['id']}/status", headers=admin_headers, json={"status": "CANDIDATE", "justification_experiment": exp["code"], "note": "lowest MAE"})
    assert ok.json()["status"] == "CANDIDATE"


def test_architecture_experiment_small(db):
    from app.ml.evaluation.experiments import run_architecture

    out = run_architecture(db, {"n_per_category": 1, "categories": ["multi_source_correlated"], "max_signals_per_instance": 2, "architectures": ["A", "B", "D"], "seed": 2000})
    archs = {r["model"]: r["metrics"] for r in out["results"]}
    assert set(archs) == {"architecture_A", "architecture_B", "architecture_D"}
    assert archs["architecture_D"]["evidence_citation_precision"] == 1.0
    assert archs["architecture_D"]["task_completion_rate"] == 1.0
    from app.models import Organization

    assert not db.query(Organization).filter(Organization.slug.like("sandbox-%")).count()  # sandboxes cleaned up
