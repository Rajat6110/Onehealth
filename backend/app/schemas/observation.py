"""Canonical observation schema shared by every connector."""
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

ObservationType = Literal["wastewater", "clinical", "animal", "environmental", "genomic", "report", "amr"]
DataOrigin = Literal["PUBLIC_API", "FILE_IMPORT", "USER_UPLOAD", "SIMULATED", "MANUAL_ENTRY"]


class SiteRef(BaseModel):
    code: str
    name: str
    site_type: str
    latitude: float | None = None
    longitude: float | None = None
    coordinate_precision: str = "exact"
    population_served: int | None = None
    geographic_area_id: str | None = None


class CanonicalRecord(BaseModel):
    """A source row mapped to the canonical model, before validation."""

    row_number: int | None = None
    observation_type: ObservationType
    pathogen_id: str | None = None
    source_record_id: str | None = None
    observed_at: datetime | None = None
    reported_at: datetime | None = None
    geography_id: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    value: float | None = None
    unit: str | None = None
    population_denominator: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    quality_flags: list[str] = Field(default_factory=list)
    is_synthetic: bool = False
    data_origin: DataOrigin
    provenance_url: str | None = None
    site: SiteRef | None = None
    detail: dict[str, Any] = Field(default_factory=dict)  # sector-specific columns
    raw: dict[str, Any] | None = None


class RecordError(BaseModel):
    row_number: int | None
    field: str | None
    code: str
    message: str
    raw: dict[str, Any] | None = None


class ObservationOut(BaseModel):
    id: UUID
    observation_type: str
    pathogen_id: str | None
    pathogen_name: str | None = None
    source_id: UUID
    source_name: str | None = None
    source_record_id: str | None
    site_id: UUID | None
    site_name: str | None = None
    geographic_area_id: str | None
    geographic_area_name: str | None = None
    observed_at: datetime
    reported_at: datetime | None
    ingested_at: datetime
    latitude: float | None
    longitude: float | None
    value: float | None
    unit: str | None
    population_denominator: float | None
    quality_flags: list[str]
    is_synthetic: bool
    data_origin: str
    provenance_url: str | None
    metadata: dict[str, Any] = Field(default_factory=dict)
    detail: dict[str, Any] = Field(default_factory=dict)
    ingestion_run_id: UUID | None = None
