"""Research experiments: reproducible configuration, execution and result storage."""
from __future__ import annotations

import hashlib
import json
import logging
import uuid

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.db.base import utcnow
from app.ml.evaluation.benchmark import BENCHMARK_VERSION
from app.models import EvaluationResult, ModelRegistry, ResearchExperiment
from app.services.detection import next_code

log = logging.getLogger("sentinel.research")
CODE_VERSION = "sentinel-0.1.0"
TYPES = ("detection", "architecture", "sampling", "forecasting")
DEFAULTS = {
    "detection": {"n_per_category": 1, "chronological_split": 0.7, "geographic_holdout": ["SYN-D05", "SYN-D06"], "eval_start": 30, "seed": 1000},
    "architecture": {"n_per_category": 1, "max_signals_per_instance": 3, "architectures": ["A", "B", "C", "D", "D_no_clinical"], "seed": 2000, "use_llm": False,
                     "categories": ["multi_source_correlated", "false_correlation", "single_source_anomaly", "geographic_confounding"]},
    "sampling": {"n_per_category": 1, "budget": 6, "max_sites": 3, "random_draws": 20, "seed": 3000, "categories": ["multi_source_correlated", "geographic_confounding", "normal_baseline"]},
    "forecasting": {"origins": 8, "seed": 4000, "streams": ["clinical", "wastewater"], "categories": ["normal_baseline", "seasonal_variation"]},
}


def config_hash(experiment_type: str, config: dict) -> str:
    canonical = json.dumps({"type": experiment_type, "config": config, "benchmark": BENCHMARK_VERSION, "code": CODE_VERSION}, sort_keys=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


def create(db: Session, org_id: uuid.UUID, experiment_type: str, name: str, config: dict | None, user_id=None) -> ResearchExperiment:
    if experiment_type not in TYPES:
        raise AppError("invalid_type", f"Use one of {', '.join(TYPES)}")
    cfg = {**DEFAULTS[experiment_type], **(config or {})}
    exp = ResearchExperiment(code=next_code(db, "EXP", ResearchExperiment, org_id), organization_id=org_id, name=name, experiment_type=experiment_type,
                             config=cfg, config_hash=config_hash(experiment_type, cfg), benchmark_version=BENCHMARK_VERSION, status="PENDING", created_by=user_id)
    db.add(exp)
    db.flush()
    return exp


def _model(db: Session, name: str, model_type: str, params: dict) -> ModelRegistry:
    m = db.query(ModelRegistry).filter_by(name=name, version="1.0").one_or_none()
    if m is None:
        m = ModelRegistry(name=name, version="1.0", model_type=model_type, params=params, status="EXPERIMENTAL", description=f"Registered by research experiment ({model_type})")
        db.add(m)
        db.flush()
    return m


def execute(db: Session, exp: ResearchExperiment) -> ResearchExperiment:
    from app.ml.evaluation import detection_experiment, experiments

    exp.status, exp.started_at = "RUNNING", utcnow()
    db.commit()
    try:
        if exp.experiment_type == "detection":
            out = detection_experiment.run(exp.config)
            mtype = "detector"
        elif exp.experiment_type == "architecture":
            out = experiments.run_architecture(db, exp.config)
            mtype = "architecture"
        elif exp.experiment_type == "sampling":
            out = experiments.run_sampling(db, exp.config)
            mtype = "sampling"
        else:
            out = experiments.run_forecasting(exp.config)
            mtype = "forecaster"
        exp = db.get(ResearchExperiment, exp.id)
        for r in out["results"]:
            m = _model(db, r["model"], mtype, {})
            db.add(EvaluationResult(experiment_id=exp.id, model_id=m.id, model_name=r["model"], split=r["split"], metrics=_j(r["metrics"]),
                                    confusion=_j(r.get("confusion", {})), extra=_j(r.get("extra", {}))))
        exp.status, exp.finished_at = "SUCCEEDED", utcnow()
        exp.config = {**exp.config, "_run_info": {k: v for k, v in out.items() if k != "results"}}
        db.commit()
    except Exception as exc:
        log.exception("experiment failed")
        db.rollback()
        exp = db.get(ResearchExperiment, exp.id)
        exp.status, exp.finished_at, exp.error_message = "FAILED", utcnow(), f"{type(exc).__name__}: {exc}"[:2000]
        db.commit()
    return exp


def job_run_experiment(experiment_id: str) -> dict:
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        exp = execute(db, db.get(ResearchExperiment, uuid.UUID(experiment_id)))
        return {"experiment": exp.code, "status": exp.status}


def _j(x):
    return json.loads(json.dumps(x, default=str))
