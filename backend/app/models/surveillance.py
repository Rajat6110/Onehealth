"""Sites, canonical observations, sector-specific detail tables and quality assessments."""
import uuid
from datetime import datetime

from geoalchemy2 import Geography
from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, Timestamps, UUIDPk, utcnow

OBSERVATION_TYPES = ("wastewater", "clinical", "animal", "environmental", "genomic", "report", "amr")
DATA_ORIGINS = ("PUBLIC_API", "FILE_IMPORT", "USER_UPLOAD", "SIMULATED", "MANUAL_ENTRY")


class SurveillanceSite(UUIDPk, Timestamps, Base):
    __tablename__ = "surveillance_sites"
    __table_args__ = (UniqueConstraint("organization_id", "code"), Index("ix_sites_location", "location", postgresql_using="gist"))
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(120))
    name: Mapped[str] = mapped_column(String(200))
    site_type: Mapped[str] = mapped_column(String(40))  # wastewater_plant | hospital | clinic | veterinary | environmental_station | farm
    geographic_area_id: Mapped[str | None] = mapped_column(ForeignKey("geographic_areas.id"), nullable=True, index=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    location = mapped_column(Geography(geometry_type="POINT", srid=4326, spatial_index=False), nullable=True)
    coordinate_precision: Mapped[str] = mapped_column(String(30), default="exact")  # exact | county_centroid | state_centroid
    population_served: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Candidate sites are registered but not yet sampled; the sampling optimiser chooses among them.
    is_candidate: Mapped[bool] = mapped_column(Boolean, default=False)
    sampling_cost: Mapped[float] = mapped_column(Float, default=1.0)
    capacity_per_week: Mapped[int] = mapped_column(Integer, default=1)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict)


class SurveillanceObservation(UUIDPk, Base):
    """Canonical, immutable observation. Rollbacks set ``is_retracted`` instead of deleting."""

    __tablename__ = "surveillance_observations"
    __table_args__ = (
        UniqueConstraint("source_id", "source_record_id", name="uq_observation_source_record"),
        CheckConstraint("latitude IS NULL OR (latitude BETWEEN -90 AND 90)", name="lat_range"),
        CheckConstraint("longitude IS NULL OR (longitude BETWEEN -180 AND 180)", name="lon_range"),
        CheckConstraint("population_denominator IS NULL OR population_denominator > 0", name="pop_positive"),
        CheckConstraint(f"observation_type IN {OBSERVATION_TYPES}", name="obs_type"),
        CheckConstraint(f"data_origin IN {DATA_ORIGINS}", name="data_origin"),
        Index("ix_obs_series", "organization_id", "observation_type", "pathogen_id", "geographic_area_id", "observed_at"),
        Index("ix_obs_location", "location", postgresql_using="gist"),
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    observation_type: Mapped[str] = mapped_column(String(30))
    pathogen_id: Mapped[str | None] = mapped_column(ForeignKey("pathogens.id"), nullable=True, index=True)
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("data_sources.id"), index=True)
    source_record_id: Mapped[str | None] = mapped_column(String(300), nullable=True)
    ingestion_run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("ingestion_runs.id"), nullable=True, index=True)
    site_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("surveillance_sites.id"), nullable=True, index=True)
    geographic_area_id: Mapped[str | None] = mapped_column(ForeignKey("geographic_areas.id"), nullable=True, index=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    reported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    location = mapped_column(Geography(geometry_type="POINT", srid=4326, spatial_index=False), nullable=True)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)  # NULL = missing, never coerced to 0
    unit: Mapped[str | None] = mapped_column(String(60), nullable=True)
    population_denominator: Mapped[float | None] = mapped_column(Float, nullable=True)
    attributes: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    quality_flags: Mapped[list[str]] = mapped_column(ARRAY(String(60)), default=list)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    data_origin: Mapped[str] = mapped_column(String(20))
    provenance_url: Mapped[str | None] = mapped_column(String(800), nullable=True)
    is_retracted: Mapped[bool] = mapped_column(Boolean, default=False)

    wastewater: Mapped["WastewaterSample | None"] = relationship(uselist=False, lazy="selectin", cascade="all, delete-orphan")
    clinical: Mapped["ClinicalAggregate | None"] = relationship(uselist=False, lazy="selectin", cascade="all, delete-orphan")
    environmental: Mapped["EnvironmentalSample | None"] = relationship(uselist=False, lazy="selectin", cascade="all, delete-orphan")
    animal: Mapped["AnimalHealthEvent | None"] = relationship(uselist=False, lazy="selectin", cascade="all, delete-orphan")
    genomic: Mapped["GenomicObservation | None"] = relationship(uselist=False, lazy="selectin", cascade="all, delete-orphan")


class _Detail:
    observation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("surveillance_observations.id", ondelete="CASCADE"), primary_key=True)


class WastewaterSample(_Detail, Base):
    __tablename__ = "wastewater_samples"
    sample_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    metric_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    normalization_method: Mapped[str | None] = mapped_column(String(80), nullable=True)
    concentration: Mapped[float | None] = mapped_column(Float, nullable=True)
    reporting_jurisdiction: Mapped[str | None] = mapped_column(String(80), nullable=True)


class ClinicalAggregate(_Detail, Base):
    __tablename__ = "clinical_aggregates"
    case_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    test_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    positivity: Mapped[float | None] = mapped_column(Float, nullable=True)
    facility_type: Mapped[str | None] = mapped_column(String(60), nullable=True)
    suppressed: Mapped[bool] = mapped_column(Boolean, default=False)  # small-cell suppression applied


class EnvironmentalSample(_Detail, Base):
    __tablename__ = "environmental_samples"
    matrix: Mapped[str | None] = mapped_column(String(60), nullable=True)  # water | soil | air | surface
    method: Mapped[str | None] = mapped_column(String(120), nullable=True)


class AnimalHealthEvent(_Detail, Base):
    __tablename__ = "animal_health_events"
    species_id: Mapped[str | None] = mapped_column(ForeignKey("animal_species.id"), nullable=True)
    official_report_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    outbreak_status: Mapped[str | None] = mapped_column(String(60), nullable=True)
    cases: Mapped[int | None] = mapped_column(Integer, nullable=True)
    deaths: Mapped[int | None] = mapped_column(Integer, nullable=True)


class GenomicObservation(_Detail, Base):
    __tablename__ = "genomic_observations"
    accession: Mapped[str | None] = mapped_column(String(120), nullable=True)
    lineage: Mapped[str | None] = mapped_column(String(120), nullable=True)
    snp_cluster: Mapped[str | None] = mapped_column(String(120), nullable=True)
    amr_genotypes: Mapped[list[str]] = mapped_column(ARRAY(String(80)), default=list)
    isolation_source: Mapped[str | None] = mapped_column(String(200), nullable=True)


class QualityAssessment(UUIDPk, Timestamps, Base):
    __tablename__ = "quality_assessments"
    ingestion_run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("ingestion_runs.id", ondelete="CASCADE"), unique=True)
    records_received: Mapped[int] = mapped_column(Integer, default=0)
    records_accepted: Mapped[int] = mapped_column(Integer, default=0)
    records_rejected: Mapped[int] = mapped_column(Integer, default=0)
    counts: Mapped[dict] = mapped_column(JSONB, default=dict)  # per-check counts
    quality_status: Mapped[str] = mapped_column(String(30))  # PASSED | REVIEW_REQUIRED | FAILED
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
