from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Context, Page, paginate, pagination, require
from app.core.audit import audit
from app.core.errors import AppError, NotFound
from app.core.ratelimit import rate_limit
from app.db.session import get_db
from app.ml.evaluation.benchmark import BENCHMARK_VERSION, CATEGORIES
from app.models import EvaluationResult, ModelRegistry, ResearchExperiment
from app.services import research
from app.tasks.queue import enqueue

router = APIRouter(prefix="/research", tags=["research"])


class ExperimentBody(BaseModel):
    experiment_type: str
    name: str = Field(min_length=3, max_length=200)
    config: dict = Field(default_factory=dict)


class ModelStatusBody(BaseModel):
    status: str = Field(pattern="^(EXPERIMENTAL|CANDIDATE|PRODUCTION|RETIRED)$")
    justification_experiment: str
    note: str = Field(min_length=5, max_length=2000)


def edict(e: ResearchExperiment, detail=False) -> dict:
    d = {"id": str(e.id), "code": e.code, "name": e.name, "experiment_type": e.experiment_type, "config_hash": e.config_hash, "benchmark_version": e.benchmark_version,
         "status": e.status, "created_at": e.created_at, "started_at": e.started_at, "finished_at": e.finished_at, "error_message": e.error_message,
         "n_results": len(e.results)}
    if detail:
        d["config"] = e.config
        d["results"] = [{"model": r.model_name, "split": r.split, "metrics": r.metrics, "confusion": r.confusion, "extra": r.extra} for r in e.results]
    return d


@router.get("/benchmarks")
def benchmarks(ctx: Context = Depends(require("research:read"))):
    return {"version": BENCHMARK_VERSION, "categories": list(CATEGORIES), "defaults": research.DEFAULTS,
            "notes": ["Deterministic: a benchmark version plus seed regenerates every instance exactly.",
                      "Weekly labels per district and stream; injected artefacts are labelled negative.",
                      "Detection thresholds and supervised models are fitted on the training split only."]}


@router.get("/experiments")
def list_experiments(ctx: Context = Depends(require("research:read")), page: Page = Depends(pagination), db: Session = Depends(get_db)):
    q = db.query(ResearchExperiment).filter_by(organization_id=ctx.organization_id).order_by(ResearchExperiment.created_at.desc())
    return paginate(q, page, edict)


@router.post("/experiments", status_code=201, dependencies=[Depends(rate_limit("experiments", 10))])
def create_experiment(body: ExperimentBody, ctx: Context = Depends(require("research:run")), db: Session = Depends(get_db)):
    exp = research.create(db, ctx.organization_id, body.experiment_type, body.name, body.config, ctx.user.id)
    audit(db, action="research.experiment.create", user=ctx.user, organization_id=ctx.organization_id, entity_type="experiment", entity_id=exp.code,
          details={"type": exp.experiment_type, "config_hash": exp.config_hash})
    db.commit()
    job = enqueue(research.job_run_experiment, str(exp.id), job_timeout=3600)
    return {"experiment": edict(exp), "job": job}


@router.get("/experiments/{code}")
def get_experiment(code: str, ctx: Context = Depends(require("research:read")), db: Session = Depends(get_db)):
    e = db.query(ResearchExperiment).filter_by(organization_id=ctx.organization_id, code=code).one_or_none()
    if e is None:
        raise NotFound("Experiment")
    return edict(e, detail=True)


@router.get("/models")
def models(ctx: Context = Depends(require("research:read")), db: Session = Depends(get_db)):
    out = []
    for m in db.query(ModelRegistry).order_by(ModelRegistry.model_type, ModelRegistry.name):
        n = db.query(EvaluationResult).filter_by(model_id=m.id).count()
        out.append({"id": str(m.id), "name": m.name, "version": m.version, "model_type": m.model_type, "status": m.status, "description": m.description,
                    "params": m.params, "evaluations": n, "created_at": m.created_at})
    return out


@router.post("/models/{model_id}/status")
def set_model_status(model_id: str, body: ModelStatusBody, ctx: Context = Depends(require("admin:settings")), db: Session = Depends(get_db)):
    m = db.query(ModelRegistry).filter_by(id=model_id).one_or_none()
    if m is None:
        raise NotFound("Model")
    exp = db.query(ResearchExperiment).filter_by(organization_id=ctx.organization_id, code=body.justification_experiment, status="SUCCEEDED").one_or_none()
    if exp is None or not any(r.model_id == m.id for r in exp.results):
        raise AppError("evaluation_required", "Promotion requires a successful experiment that evaluated this model", 409)
    prev = m.status
    m.status = body.status
    audit(db, action="research.model.status", user=ctx.user, organization_id=ctx.organization_id, entity_type="model", entity_id=m.id,
          details={"from": prev, "to": body.status, "experiment": exp.code, "note": body.note})
    db.commit()
    return {"id": str(m.id), "name": m.name, "status": m.status}


@router.get("/evaluations")
def evaluations(ctx: Context = Depends(require("research:read")), model: str | None = None, db: Session = Depends(get_db)):
    q = db.query(EvaluationResult).join(ResearchExperiment).filter(ResearchExperiment.organization_id == ctx.organization_id)
    if model:
        q = q.filter(EvaluationResult.model_name == model)
    return [{"experiment_id": str(r.experiment_id), "model": r.model_name, "split": r.split, "metrics": r.metrics, "created_at": r.created_at}
            for r in q.order_by(EvaluationResult.created_at.desc()).limit(500)]
