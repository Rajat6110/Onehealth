"""Idempotent seeding of reference data, roles, a demo organisation and demo accounts.

Demo data is synthetic and labelled as such. Demo passwords come from ``DEMO_PASSWORD``;
in production no demo accounts are created unless that variable is set explicitly.
"""
import logging

from geoalchemy2.elements import WKTElement
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models import (
    AnimalSpecies,
    DataSource,
    GeographicArea,
    ModelRegistry,
    Organization,
    OrganizationMember,
    Pathogen,
    PathogenTaxonomy,
    Role,
    SignalModel,
    User,
)
from app.services import reference_data as ref
from app.services.identity import ensure_roles

log = logging.getLogger("sentinel.seed")

DEMO_ORG_SLUG = "demo-public-health-lab"
DEMO_USERS = [
    ("admin@sentinel.demo", "Demo Administrator", "ADMIN"),
    ("analyst@sentinel.demo", "Demo Surveillance Analyst", "SURVEILLANCE_ANALYST"),
    ("researcher@sentinel.demo", "Demo Researcher", "RESEARCHER"),
    ("reviewer@sentinel.demo", "Demo Reviewer", "REVIEWER"),
    ("viewer@sentinel.demo", "Demo Viewer", "VIEWER"),
]

SOURCE_CATALOG = [
    dict(key="cdc_nwss_metrics", name="CDC NWSS — SARS-CoV-2 wastewater metrics (2ew6-ywp6)", connector_type="cdc_nwss",
         source_kind="wastewater", homepage_url="https://www.cdc.gov/nwss/", license="https://www.usa.gov/government-works",
         update_frequency="Weekly (Fridays)", reliability_score=0.85, dependency_group="cdc_nwss", status="CONFIGURED",
         description="National Wastewater Surveillance System public metric data via the Socrata SODA API.",
         config={"dataset_id": "2ew6-ywp6", "page_size": 50000, "max_pages": 4, "min_sync_interval_hours": 24, "jurisdictions": []}),
    dict(key="cdc_nwss_wval", name="CDC Wastewater Viral Activity Level (atcp-73re)", connector_type="cdc_nwss",
         source_kind="wastewater", homepage_url="https://www.cdc.gov/wastewater", license="https://www.usa.gov/government-works",
         update_frequency="Weekly (Fridays)", reliability_score=0.85, dependency_group="cdc_nwss", status="DISABLED",
         description="Disabled: the column layout of this dataset has not been verified yet.", config={"dataset_id": "atcp-73re"}),
    dict(key="cdc_nwss_csv", name="CDC NWSS CSV export (file import)", connector_type="cdc_nwss_file", source_kind="wastewater",
         homepage_url="https://www.cdc.gov/nwss/", license="https://www.usa.gov/government-works", update_frequency="On import",
         reliability_score=0.85, dependency_group="cdc_nwss", status="UNCONFIGURED",
         description="Import a CSV downloaded from data.cdc.gov dataset 2ew6-ywp6.", config={}),
    dict(key="woah_wahis", name="WOAH WAHIS animal-health events (file import)", connector_type="wahis_file", source_kind="animal",
         homepage_url="https://wahis.woah.org/", license="WOAH terms of use", update_frequency="On import", reliability_score=0.8,
         dependency_group="woah", status="UNCONFIGURED", description="Validated public WAHIS event exports.", config={}),
    dict(key="who_glass", name="WHO GLASS AMR indicators (file import)", connector_type="glass_file", source_kind="amr",
         homepage_url="https://www.who.int/data/gho/data/themes/topics/global-antimicrobial-resistance-surveillance-system-glass",
         license="WHO terms of use", update_frequency="On import", reliability_score=0.8, dependency_group="who_glass",
         status="UNCONFIGURED", description="Published aggregated AMR indicators only.", config={}),
    dict(key="ncbi_pathogens", name="NCBI Pathogen Detection metadata (file import)", connector_type="ncbi_file", source_kind="genomic",
         homepage_url="https://www.ncbi.nlm.nih.gov/pathogens/", license="NCBI public data policy", update_frequency="On import",
         reliability_score=0.75, dependency_group="ncbi", status="UNCONFIGURED", description="Isolate metadata exports.", config={}),
    dict(key="idsp_reports", name="India IDSP publications register", connector_type="idsp_register", source_kind="report",
         homepage_url="https://idsp.mohfw.gov.in/", license="Government of India public information", update_frequency="Weekly",
         reliability_score=0.7, dependency_group="idsp", status="UNCONFIGURED",
         description="Manual register of public IDSP weekly reports and notices. The login-protected portal is never accessed.", config={}),
    dict(key="user_upload", name="User uploads (CSV / JSON)", connector_type="upload", source_kind="mixed", homepage_url=None,
         license="Provided by uploader", update_frequency="On upload", reliability_score=0.6, dependency_group=None,
         status="CONFIGURED", description="Generic upload with column mapping and validation.", config={}),
    dict(key="synthetic", name="Synthetic scenario generator (SIMULATED)", connector_type="synthetic", source_kind="mixed",
         homepage_url=None, license="Simulated data", update_frequency="On demand", reliability_score=1.0, dependency_group=None,
         status="CONFIGURED", is_synthetic=True, description="Clearly labelled simulated multi-source data for development and research.",
         config={}),
]

DETECTORS = [
    ("robust_z", "1.0", "robust_zscore", {"window": 12, "threshold": 3.5}, "Median/MAD z-score against a trailing window."),
    ("ewma", "1.0", "ewma", {"lambda": 0.3, "L": 3.0, "window": 12}, "EWMA control chart."),
    ("cusum", "1.0", "cusum", {"k": 0.5, "h": 5.0, "window": 12}, "One-sided upper CUSUM on standardised values."),
    ("stl_residual", "1.0", "stl", {"period": 52, "threshold": 3.5}, "Seasonal-trend decomposition residual test."),
    ("changepoint", "1.0", "changepoint", {"min_size": 4, "threshold": 3.0}, "Mean-shift change-point test."),
    ("ensemble", "1.0", "ensemble", {"min_votes": 2}, "Signal raised when at least two detectors agree."),
]


def _point(lat, lon):
    return WKTElement(f"POINT({lon} {lat})", srid=4326) if lat is not None and lon is not None else None


def seed_reference(db: Session) -> None:
    for pid, name, ptype, tax in ref.PATHOGENS:
        if not db.get(Pathogen, pid):
            db.add(Pathogen(id=pid, name=name, pathogen_type=ptype))
            for rank, tname in tax:
                db.add(PathogenTaxonomy(pathogen_id=pid, rank=rank, name=tname))
    for sid, common, sci, cat in ref.SPECIES:
        if not db.get(AnimalSpecies, sid):
            db.add(AnimalSpecies(id=sid, common_name=common, scientific_name=sci, category=cat))
    if not db.get(GeographicArea, "US"):
        db.add(GeographicArea(id="US", name="United States", level="country", country_code="USA", latitude=39.8, longitude=-98.6, centroid=_point(39.8, -98.6)))
    if not db.get(GeographicArea, "IN"):
        db.add(GeographicArea(id="IN", name="India", level="country", country_code="IND", latitude=22.0, longitude=79.0, centroid=_point(22.0, 79.0)))
    db.flush()
    for abbr, name, _fips, lat, lon in ref.US_STATES:
        aid = f"US-{abbr}"
        if not db.get(GeographicArea, aid):
            db.add(GeographicArea(id=aid, name=name, level="state", parent_id="US", country_code="USA", latitude=lat, longitude=lon, centroid=_point(lat, lon)))
    rid, rname, rlat, rlon = ref.SYNTHETIC_REGION
    if not db.get(GeographicArea, rid):
        db.add(GeographicArea(id=rid, name=rname, level="region", latitude=rlat, longitude=rlon, centroid=_point(rlat, rlon), is_synthetic=True))
        db.flush()
    for did, dname, lat, lon, pop in ref.SYNTHETIC_DISTRICTS:
        if not db.get(GeographicArea, did):
            db.add(GeographicArea(id=did, name=dname, level="district", parent_id=rid, latitude=lat, longitude=lon, centroid=_point(lat, lon), population=pop, is_synthetic=True))
    for name, version, method, params, desc in DETECTORS:
        if not db.query(SignalModel).filter_by(name=name, version=version).first():
            db.add(SignalModel(name=name, version=version, method=method, params=params, description=desc))
        if not db.query(ModelRegistry).filter_by(name=name, version=version, model_type="detector").first():
            db.add(ModelRegistry(name=name, version=version, model_type="detector", params=params, status="PRODUCTION" if name == "ensemble" else "CANDIDATE", description=desc))
    db.flush()


def ensure_sources(db: Session, org: Organization) -> None:
    from app.models import SourceConfiguration

    for spec in SOURCE_CATALOG:
        spec = dict(spec)
        config = spec.pop("config")
        if db.query(DataSource).filter_by(organization_id=org.id, key=spec["key"]).first():
            continue
        ds = DataSource(organization_id=org.id, **spec)
        db.add(ds)
        db.flush()
        if config:
            db.add(SourceConfiguration(data_source_id=ds.id, config=config, version=1))
    db.flush()


def seed_demo(db: Session) -> Organization | None:
    s = get_settings()
    password = s.demo_password or ("sentinel-demo-2026" if s.environment != "production" else None)
    if password is None:
        log.info("Skipping demo accounts: DEMO_PASSWORD not set in production")
        return None
    org = db.query(Organization).filter_by(slug=DEMO_ORG_SLUG).one_or_none()
    if org is None:
        org = Organization(name="Demo Public Health Lab (synthetic demo workspace)", slug=DEMO_ORG_SLUG)
        db.add(org)
        db.flush()
    for email, name, role_name in DEMO_USERS:
        user = db.query(User).filter_by(email=email).one_or_none()
        if user is None:
            user = User(email=email, full_name=name, password_hash=hash_password(password))
            db.add(user)
            db.flush()
        if not db.query(OrganizationMember).filter_by(user_id=user.id, organization_id=org.id).first():
            role = db.query(Role).filter_by(name=role_name).one()
            db.add(OrganizationMember(user_id=user.id, organization_id=org.id, role_id=role.id))
    ensure_sources(db, org)
    db.flush()
    return org


def run_seed(db: Session, demo: bool = True) -> Organization | None:
    ensure_roles(db)
    seed_reference(db)
    org = seed_demo(db) if demo else None
    db.commit()
    return org
