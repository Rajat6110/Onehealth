"""File upload (preview → confirm), import history, error download and rollback."""
import csv
import hashlib
import io
import json

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Context, Page, paginate, pagination, require
from app.core.audit import audit
from app.core.config import get_settings
from app.core.errors import AppError, NotFound
from app.core.ratelimit import rate_limit
from app.db.base import utcnow
from app.db.session import get_db
from app.ingestion.connectors.base import FetchResult
from app.ingestion.connectors.cdc_nwss import CDCNWSSConnector
from app.ingestion.connectors.file_import import KIND_FIELDS, FileParseError, normalize_upload, parse_file, suggest_mapping
from app.ingestion.pipelines.ingest import area_lookup, ingest_records, rollback_run, validate_batch
from app.ingestion.validators.records import detect_pii_columns, quality_status
from app.models import DataSource, IngestionError, IngestionRun, QualityAssessment
from app.services import serializers as ser
from app.services.sources import load_synthetic

router = APIRouter(prefix="/ingestion", tags=["ingestion"])

FILE_SOURCES = {"cdc_nwss_file", "wahis_file", "glass_file", "ncbi_file", "idsp_register", "upload"}
SOURCE_KIND = {"wahis_file": "animal", "glass_file": "amr", "ncbi_file": "genomic", "idsp_register": "report"}


async def _read(file: UploadFile) -> bytes:
    limit = get_settings().max_upload_mb * 1024 * 1024
    content = await file.read(limit + 1)
    if len(content) > limit:
        raise AppError("file_too_large", f"File exceeds {get_settings().max_upload_mb} MB", 413)
    if not content:
        raise AppError("empty_file", "The uploaded file is empty")
    return content


def _source(db: Session, ctx: Context, source_id: str) -> DataSource:
    s = db.query(DataSource).filter_by(id=source_id, organization_id=ctx.organization_id).one_or_none()
    if s is None:
        raise NotFound("Data source")
    if s.connector_type not in FILE_SOURCES:
        raise AppError("not_file_source", "This source does not accept file imports")
    if s.status == "DISABLED":
        raise AppError("source_disabled", "This source is disabled", 409)
    return s


def _normalize(db: Session, s: DataSource, df, kind: str, mapping: dict, default_pathogen: str | None, is_synthetic: bool):
    if s.connector_type == "cdc_nwss_file":
        conn = CDCNWSSConnector(data_origin="FILE_IMPORT", is_synthetic=is_synthetic)
        missing = [c for c in ("wwtp_id", "key_plot_id", "date_end", "wwtp_jurisdiction") if c not in df.columns]
        if missing:
            raise FileParseError(f"Not a CDC NWSS metric export: missing columns {', '.join(missing)}")
        rows = df.to_dict(orient="records")
        return conn.normalize(FetchResult(rows=rows, provenance_url="https://data.cdc.gov/resource/2ew6-ywp6.json"))
    origin = "USER_UPLOAD" if s.connector_type == "upload" else "FILE_IMPORT"
    return normalize_upload(df, kind, mapping, data_origin=origin, is_synthetic=is_synthetic, area_lookup=area_lookup(db),
                            provenance_url=s.homepage_url, default_pathogen=default_pathogen, source_key=s.key)


def _kind_for(s: DataSource, kind: str | None) -> str:
    k = SOURCE_KIND.get(s.connector_type) or kind or ("wastewater" if s.connector_type == "cdc_nwss_file" else None)
    if not k or k not in KIND_FIELDS:
        raise AppError("kind_required", f"Choose an observation kind: {', '.join(KIND_FIELDS)}")
    return k


@router.post("/uploads/preview", dependencies=[Depends(rate_limit("upload", 30))])
async def preview(file: UploadFile = File(...), source_id: str = Form(...), kind: str | None = Form(None),
                  mapping: str | None = Form(None), default_pathogen: str | None = Form(None), is_synthetic: bool = Form(False),
                  ctx: Context = Depends(require("ingestion:upload")), db: Session = Depends(get_db)):
    s = _source(db, ctx, source_id)
    content = await _read(file)
    try:
        df = parse_file(content, file.filename or "upload.csv")
    except FileParseError as exc:
        raise AppError("parse_error", str(exc)) from exc
    pii = detect_pii_columns(list(df.columns))
    if pii:
        raise AppError("pii_detected", "The file appears to contain personal identifiers; only aggregated data may be imported.",
                       422, {"columns": pii})
    k = _kind_for(s, kind)
    m = json.loads(mapping) if mapping else suggest_mapping(list(df.columns), k)
    try:
        records, pre_errors = _normalize(db, s, df, k, m, default_pathogen, is_synthetic)
    except FileParseError as exc:
        return {"columns": list(df.columns), "kind": k, "mapping": m, "fields": list(m.keys()), "row_count": len(df),
                "preview": df.head(20).to_dict(orient="records"), "mapping_error": str(exc), "validation": None}
    result = validate_batch(db, s, records)
    received = len(records) + len(pre_errors)
    counts = dict(result.counts)
    sha = hashlib.sha256(content).hexdigest()
    run = IngestionRun(organization_id=ctx.organization_id, data_source_id=s.id, status="PREVIEW", trigger="upload",
                       file_name=file.filename, file_sha256=sha, created_by=ctx.user.id,
                       params={"kind": k, "mapping": m, "default_pathogen": default_pathogen, "is_synthetic": is_synthetic})
    db.add(run)
    db.commit()
    errors = (pre_errors + result.errors)[:200]
    return {
        "preview_id": str(run.id), "columns": list(df.columns), "kind": k, "mapping": m, "fields": list(m.keys()), "row_count": len(df),
        "preview": df.head(20).to_dict(orient="records"),
        "normalized_preview": [r.model_dump(mode="json", exclude={"raw"}) for r in result.accepted[:20]],
        "validation": {"received": received, "accepted": len(result.accepted), "rejected": received - len(result.accepted),
                       "counts": counts, "quality_status": quality_status(received, len(result.accepted), counts),
                       "missing_values": counts.get("missing_values", 0), "duplicates": counts.get("duplicates", 0)},
        "errors": [e.model_dump() for e in errors],
    }


@router.post("/uploads/{preview_id}/confirm", dependencies=[Depends(rate_limit("upload", 30))])
async def confirm(preview_id: str, file: UploadFile = File(...), ctx: Context = Depends(require("ingestion:upload")), db: Session = Depends(get_db)):
    run = db.query(IngestionRun).filter_by(id=preview_id, organization_id=ctx.organization_id).one_or_none()
    if run is None or run.status != "PREVIEW":
        raise AppError("invalid_preview", "Preview not found or already used", 409)
    content = await _read(file)
    if hashlib.sha256(content).hexdigest() != run.file_sha256:
        raise AppError("file_changed", "The file differs from the previewed file; preview it again", 409)
    s = _source(db, ctx, str(run.data_source_id))
    p = run.params or {}
    df = parse_file(content, run.file_name or "upload.csv")
    try:
        records, pre_errors = _normalize(db, s, df, p["kind"], p["mapping"], p.get("default_pathogen"), p.get("is_synthetic", False))
    except FileParseError as exc:
        raise AppError("parse_error", str(exc)) from exc
    run = ingest_records(db, source=s, records=records, pre_errors=pre_errors, run=run, user_id=ctx.user.id)
    audit(db, action="ingestion.import", user=ctx.user, organization_id=ctx.organization_id, entity_type="ingestion_run", entity_id=run.id,
          details={"file": run.file_name, "accepted": run.records_accepted, "rejected": run.records_rejected})
    db.commit()
    qa = db.query(QualityAssessment).filter_by(ingestion_run_id=run.id).one_or_none()
    return ser.run_dict(run, s.name, qa)


class SyntheticRequest(BaseModel):
    scenario: str = "demo_one_health"
    pathogen: str = "influenza-a"
    weeks: int = Field(104, ge=30, le=260)
    seed: int = 42
    baseline_incidence: float = Field(12.0, gt=0, le=1000)
    noise: float = Field(0.15, ge=0, le=1.0)


@router.post("/synthetic", dependencies=[Depends(rate_limit("synthetic", 10))])
def synthetic(body: SyntheticRequest, ctx: Context = Depends(require("ingestion:upload")), db: Session = Depends(get_db)):
    from app.ingestion.connectors.synthetic import ScenarioConfig

    cfg = ScenarioConfig(name=body.scenario, pathogen=body.pathogen, weeks=body.weeks, seed=body.seed,
                         baseline_incidence=body.baseline_incidence, noise=body.noise)
    out = load_synthetic(db, ctx.organization_id, cfg, ctx.user.id)
    audit(db, action="ingestion.synthetic", user=ctx.user, organization_id=ctx.organization_id, details=body.model_dump())
    db.commit()
    return out


@router.get("")
def list_runs(ctx: Context = Depends(require("sources:read")), page: Page = Depends(pagination), status: str | None = None, db: Session = Depends(get_db)):
    q = db.query(IngestionRun).filter(IngestionRun.organization_id == ctx.organization_id, IngestionRun.status != "PREVIEW")
    if status:
        q = q.filter(IngestionRun.status == status)
    q = q.order_by(IngestionRun.created_at.desc())
    names = dict(db.query(DataSource.id, DataSource.name).filter_by(organization_id=ctx.organization_id).all())
    qa = {x.ingestion_run_id: x for x in db.query(QualityAssessment).join(IngestionRun).filter(IngestionRun.organization_id == ctx.organization_id).all()}
    return paginate(q, page, lambda r: ser.run_dict(r, names.get(r.data_source_id), qa.get(r.id)))


def _run(db, ctx, run_id) -> IngestionRun:
    r = db.query(IngestionRun).filter_by(id=run_id, organization_id=ctx.organization_id).one_or_none()
    if r is None:
        raise NotFound("Ingestion run")
    return r


@router.get("/{run_id}")
def get_run(run_id: str, ctx: Context = Depends(require("sources:read")), db: Session = Depends(get_db)):
    r = _run(db, ctx, run_id)
    qa = db.query(QualityAssessment).filter_by(ingestion_run_id=r.id).one_or_none()
    src = db.get(DataSource, r.data_source_id)
    data = ser.run_dict(r, src.name if src else None, qa)
    data["errors"] = [{"row_number": e.row_number, "field": e.field, "code": e.error_code, "message": e.message}
                      for e in db.query(IngestionError).filter_by(ingestion_run_id=r.id).order_by(IngestionError.id).limit(200)]
    if "ground_truth" in (r.params or {}):
        data["ground_truth"] = r.params["ground_truth"]
    return data


@router.get("/{run_id}/errors.csv")
def errors_csv(run_id: str, ctx: Context = Depends(require("sources:read")), db: Session = Depends(get_db)):
    r = _run(db, ctx, run_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["row_number", "field", "error_code", "message", "raw_record"])
    for e in db.query(IngestionError).filter_by(ingestion_run_id=r.id).order_by(IngestionError.id):
        w.writerow([e.row_number, e.field, e.error_code, e.message, json.dumps(e.raw_record) if e.raw_record else ""])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="ingestion-{r.id}-errors.csv"'})


@router.post("/{run_id}/rollback")
def rollback(run_id: str, ctx: Context = Depends(require("sources:manage")), db: Session = Depends(get_db)):
    r = _run(db, ctx, run_id)
    if r.status not in ("SUCCEEDED", "FAILED"):
        raise AppError("not_rollbackable", f"Runs in status {r.status} cannot be rolled back", 409)
    n = rollback_run(db, r, ctx.user.id)
    audit(db, action="ingestion.rollback", user=ctx.user, organization_id=ctx.organization_id, entity_type="ingestion_run", entity_id=r.id, details={"retracted": n})
    db.commit()
    return {"id": str(r.id), "status": r.status, "observations_retracted": n, "at": utcnow()}
