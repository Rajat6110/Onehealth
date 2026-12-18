"""Common connector interface."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from app.ingestion.validators.records import ValidationResult, validate_records
from app.schemas.observation import CanonicalRecord, RecordError


@dataclass
class ConnectorMetadata:
    key: str
    name: str
    source_kind: str
    data_origin: str
    homepage_url: str | None
    license: str | None
    update_frequency: str | None
    is_synthetic: bool = False
    expected_columns: list[str] = field(default_factory=list)
    notes: str = ""


@dataclass
class FetchResult:
    rows: list[dict[str, Any]]
    provenance_url: str | None = None
    pages: int = 0
    params: dict[str, Any] = field(default_factory=dict)


class SurveillanceConnector(ABC):
    """fetch → normalize → validate. Persisting is done by the ingestion pipeline."""

    @abstractmethod
    async def fetch(self, config: dict[str, Any]) -> FetchResult: ...

    @abstractmethod
    def normalize(self, raw_data: FetchResult) -> tuple[list[CanonicalRecord], list[RecordError]]: ...

    def validate(self, records: list[CanonicalRecord], **context) -> ValidationResult:
        return validate_records(records, **context)

    @abstractmethod
    def get_metadata(self) -> ConnectorMetadata: ...
