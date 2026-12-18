from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import String, and_, cast, func, or_, select, text
from sqlalchemy.orm import Session

from app.api.deps import Context, Page, paginate, pagination, require
from app.core.errors import NotFound
from app.db.session import get_db
from app.models import (
    DataSource,
    EvidenceItem,
    GeographicArea,
    Investigation,
    Pathogen,
    SurveillanceSite,
)
from app.models import SurveillanceObservation as Obs
from app.services.serializers import observation_dict, site_dict

router = APIRouter(tags=["observations"])

SORTS = {"observed_at": Obs.observed_at, "value": Obs.value, "ingested_at": Obs.ingested_at, "observation_type": Obs.observation_type}


def name_maps(db: Session, org_id) -> dict:
    names: dict = {}
    for p in db.query(Pathogen.id, Pathogen.name):
        names[("pathogen", p.id)] = p.name
    for s in db.query(DataSource.id, DataSource.name).filter_by(organization_id=org_id):
        names[("source", s.id)] = s.name
    for a in db.query(GeographicArea.id, GeographicArea.name):
        names[("area", a.id)] = a.name
    for s in db.query(SurveillanceSite.id, SurveillanceSite.name).filter_by(organization_id=org_id):
        names[("site", s.id)] = s.name
    return names


def filtered(db: Session, ctx: Context, *, source_id=None, pathogen_id=None, geography_id=None, observation_type=None,
             date_from=None, date_to=None, q=None, synthetic=None, site_id=None, include_retracted=False):
    query = db.query(Obs).filter(Obs.organization_id == ctx.organization_id)
    if not include_retracted:
        query = query.filter(Obs.is_retracted.is_(False))
    if source_id:
        query = query.filter(Obs.source_id == source_id)
    if pathogen_id:
        query = query.filter(Obs.pathogen_id == pathogen_id)
    if geography_id:
        child_ids = select(GeographicArea.id).where(or_(GeographicArea.id == geography_id, GeographicArea.parent_id == geography_id))
        query = query.filter(Obs.geographic_area_id.in_(child_ids))
    if observation_type:
        query = query.filter(Obs.observation_type.in_(observation_type.split(",")))
    if site_id:
        query = query.filter(Obs.site_id == site_id)
    if date_from:
        query = query.filter(Obs.observed_at >= date_from)
    if date_to:
        query = query.filter(Obs.observed_at <= date_to)
    if synthetic is not None:
        query = query.filter(Obs.is_synthetic.is_(synthetic))
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Obs.source_record_id.ilike(like), cast(Obs.id, String).ilike(like), Obs.geographic_area_id.ilike(like)))
    return query


@router.get("/observations")
def list_observations(ctx: Context = Depends(require("observations:read")), page: Page = Depends(pagination),
                      source_id: str | None = None, pathogen_id: str | None = None, geography_id: str | None = None,
                      observation_type: str | None = None, date_from: datetime | None = None, date_to: datetime | None = None,
                      q: str | None = None, synthetic: bool | None = None, site_id: str | None = None,
                      sort: str = Query("observed_at"), order: str = Query("desc", pattern="^(asc|desc)$"), db: Session = Depends(get_db)):
    query = filtered(db, ctx, source_id=source_id, pathogen_id=pathogen_id, geography_id=geography_id, observation_type=observation_type,
                     date_from=date_from, date_to=date_to, q=q, synthetic=synthetic, site_id=site_id)
    col = SORTS.get(sort, Obs.observed_at)
    query = query.order_by(col.desc().nullslast() if order == "desc" else col.asc().nullsfirst(), Obs.id)
    names = name_maps(db, ctx.organization_id)
    return paginate(query, page, lambda o: observation_dict(o, names))


@router.get("/observations/series")
def series(ctx: Context = Depends(require("observations:read")), observation_type: str = Query(...), pathogen_id: str | None = None,
           geography_id: str | None = None, site_id: str | None = None, date_from: datetime | None = None, date_to: datetime | None = None,
           db: Session = Depends(get_db)):
    """Weekly aggregated series for charts."""
    query = filtered(db, ctx, observation_type=observation_type, pathogen_id=pathogen_id, geography_id=geography_id, site_id=site_id,
                     date_from=date_from, date_to=date_to)
    week = func.date_trunc("week", Obs.observed_at).label("week")
    rows = query.with_entities(week, func.sum(Obs.value), func.avg(Obs.value), func.count(Obs.id), func.count(Obs.value),
                               func.bool_or(Obs.is_synthetic)).group_by(week).order_by(week).all()
    return [{"week": r[0], "sum": r[1], "mean": r[2], "n": r[3], "n_with_value": r[4], "is_synthetic": r[5]} for r in rows]


@router.get("/observations/geojson")
def geojson(ctx: Context = Depends(require("observations:read")), observation_type: str | None = None, pathogen_id: str | None = None,
            date_from: datetime | None = None, date_to: datetime | None = None, synthetic: bool | None = None, db: Session = Depends(get_db)):
    """Latest observation per site (or per area when no site) within the window, as GeoJSON points."""
    query = filtered(db, ctx, observation_type=observation_type, pathogen_id=pathogen_id, date_from=date_from, date_to=date_to,
                     synthetic=synthetic).filter(Obs.latitude.isnot(None))
    sub = query.with_entities(Obs.id, func.row_number().over(
        partition_by=(func.coalesce(cast(Obs.site_id, String), Obs.geographic_area_id), Obs.observation_type, Obs.pathogen_id),
        order_by=Obs.observed_at.desc()).label("rn")).subquery()
    latest = db.query(Obs).join(sub, and_(sub.c.id == Obs.id, sub.c.rn == 1)).limit(5000).all()
    names = name_maps(db, ctx.organization_id)
    feats = []
    for o in latest:
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [o.longitude, o.latitude]},
                      "properties": {"id": str(o.id), "observation_type": o.observation_type, "pathogen_id": o.pathogen_id,
                                     "pathogen_name": names.get(("pathogen", o.pathogen_id)), "value": o.value, "unit": o.unit,
                                     "observed_at": o.observed_at.isoformat(), "is_synthetic": o.is_synthetic,
                                     "site_name": names.get(("site", o.site_id)), "area": names.get(("area", o.geographic_area_id)),
                                     "coordinate_precision": "state_centroid" if "COORDINATE_STATE_CENTROID" in (o.quality_flags or []) else "site",
                                     "quality_flags": o.quality_flags or []}})
    return {"type": "FeatureCollection", "features": feats}


@router.get("/observations/{obs_id}")
def get_observation(obs_id: str, ctx: Context = Depends(require("observations:read")), db: Session = Depends(get_db)):
    o = db.query(Obs).filter(Obs.id == obs_id, Obs.organization_id == ctx.organization_id).one_or_none()
    if o is None:
        raise NotFound("Observation")
    names = name_maps(db, ctx.organization_id)
    data = observation_dict(o, names)
    data["raw_source_record"] = (o.attributes or {})
    win = (o.observed_at - timedelta(days=28), o.observed_at + timedelta(days=28))
    series_q = db.query(Obs).filter(Obs.organization_id == ctx.organization_id, Obs.is_retracted.is_(False),
                                    Obs.observation_type == o.observation_type, Obs.pathogen_id == o.pathogen_id,
                                    Obs.observed_at.between(*win), Obs.id != o.id)
    series_q = series_q.filter(Obs.site_id == o.site_id) if o.site_id else series_q.filter(Obs.geographic_area_id == o.geographic_area_id)
    data["related_same_series"] = [observation_dict(x, names) for x in series_q.order_by(Obs.observed_at).limit(12)]
    nearby = []
    if o.location is not None:
        nearby_q = db.query(Obs).filter(Obs.organization_id == ctx.organization_id, Obs.is_retracted.is_(False), Obs.id != o.id,
                                        Obs.observation_type != o.observation_type,
                                        Obs.observed_at.between(o.observed_at - timedelta(days=14), o.observed_at + timedelta(days=14)),
                                        func.ST_DWithin(Obs.location, o.location, 50_000))
        nearby = [observation_dict(x, names) for x in nearby_q.order_by(Obs.observed_at.desc()).limit(12)]
    data["related_nearby"] = nearby
    data["related_note"] = "Nearby observations share space and time only; proximity is not evidence of a causal link."
    inv_ids = db.query(EvidenceItem.investigation_id).filter(EvidenceItem.observation_ids.any(o.id)).distinct().subquery()
    data["investigations"] = [{"id": str(i.id), "code": i.code, "title": i.title, "status": i.status}
                              for i in db.query(Investigation).filter(Investigation.id.in_(select(inv_ids)))]
    return data


@router.get("/sites")
def list_sites(ctx: Context = Depends(require("observations:read")), candidate: bool | None = None, site_type: str | None = None,
               geography_id: str | None = None, db: Session = Depends(get_db)):
    q = db.query(SurveillanceSite).filter_by(organization_id=ctx.organization_id)
    if candidate is not None:
        q = q.filter(SurveillanceSite.is_candidate.is_(candidate))
    if site_type:
        q = q.filter(SurveillanceSite.site_type == site_type)
    if geography_id:
        q = q.filter(SurveillanceSite.geographic_area_id == geography_id)
    sites = q.order_by(SurveillanceSite.name).limit(5000).all()
    last = dict(db.query(Obs.site_id, func.max(Obs.observed_at)).filter(Obs.organization_id == ctx.organization_id, Obs.is_retracted.is_(False))
                .group_by(Obs.site_id).all())
    out = []
    for s in sites:
        d = site_dict(s)
        d["last_observed_at"] = last.get(s.id)
        out.append(d)
    return out


@router.get("/reference/pathogens")
def pathogens(db: Session = Depends(get_db), ctx: Context = Depends(require("observations:read"))):
    return [{"id": p.id, "name": p.name, "pathogen_type": p.pathogen_type} for p in db.query(Pathogen).order_by(Pathogen.name)]


@router.get("/reference/areas")
def areas(level: str | None = None, parent_id: str | None = None, db: Session = Depends(get_db), ctx: Context = Depends(require("observations:read"))):
    q = db.query(GeographicArea)
    if level:
        q = q.filter(GeographicArea.level == level)
    if parent_id:
        q = q.filter(GeographicArea.parent_id == parent_id)
    return [{"id": a.id, "name": a.name, "level": a.level, "parent_id": a.parent_id, "latitude": a.latitude, "longitude": a.longitude,
             "population": a.population, "is_synthetic": a.is_synthetic} for a in q.order_by(GeographicArea.name).limit(5000)]


_ = text
