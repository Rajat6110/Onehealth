"""Deterministic record and batch validation. No LLM ever decides acceptance."""
from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from app.schemas.observation import CanonicalRecord, RecordError

PII_COLUMN_HINTS = ("patient_name", "first_name", "last_name", "full_name", "dob", "date_of_birth", "mrn", "medical_record",
                    "address", "phone", "email", "aadhaar", "ssn", "social_security", "national_id", "passport")

# Plausible units per observation type. Anything else is accepted with an UNEXPECTED_UNIT flag.
EXPECTED_UNITS: dict[str, set[str]] = {
    "wastewater": {"copies/l", "copies/ml", "gc/l", "copies/person/day", "percentile_of_site_history", "normalized_concentration",
                   "log10_copies/l", "wval", "percent_change_15d"},
    "clinical": {"cases", "cases/100k", "tests", "percent_positive"},
    "animal": {"cases", "outbreaks", "animals_affected"},
    "environmental": {"copies/l", "cfu/100ml", "mpn/100ml", "detected", "ug/l", "index"},
    "genomic": {"isolates", "sequences", "count"},
    "report": {"cases", "events", "count"},
    "amr": {"percent_resistant", "percent", "count"},
}
RANGES: dict[str, tuple[float, float]] = {
    "percentile_of_site_history": (0, 100), "percent_positive": (0, 100), "percent_resistant": (0, 100), "percent": (0, 100),
}
NON_NEGATIVE_TYPES = {"clinical", "animal", "genomic", "report", "amr"}


@dataclass
class ValidationResult:
    accepted: list[CanonicalRecord] = field(default_factory=list)
    errors: list[RecordError] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=lambda: defaultdict(int))

    @property
    def received(self) -> int:
        return len(self.accepted) + len({(e.row_number) for e in self.errors if e.code != "WARNING"})


def detect_pii_columns(columns: list[str]) -> list[str]:
    hits = []
    for c in columns:
        norm = c.strip().lower().replace(" ", "_")
        if any(h == norm or norm.startswith(h) or norm.endswith(h) for h in PII_COLUMN_HINTS):
            hits.append(c)
    return hits


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def validate_records(records: list[CanonicalRecord], *, existing_keys: set[str] | None = None, min_group_size: int = 5,
                     now: datetime | None = None, stale_after_days: int = 730, known_pathogens: set[str] | None = None,
                     known_areas: set[str] | None = None) -> ValidationResult:
    now = now or datetime.now(timezone.utc)
    existing_keys = existing_keys or set()
    res = ValidationResult()
    seen: dict[str, CanonicalRecord] = {}

    def reject(rec: CanonicalRecord, code: str, message: str, fld: str | None = None) -> None:
        res.errors.append(RecordError(row_number=rec.row_number, field=fld, code=code, message=message, raw=rec.raw))
        res.counts[code.lower()] += 1

    for rec in records:
        flags = list(rec.quality_flags)
        # 3. invalid / missing dates
        if rec.observed_at is None:
            reject(rec, "INVALID_DATE", "observed_at is missing or could not be parsed", "observed_at")
            res.counts["invalid_dates"] += 1
            continue
        rec.observed_at = _aware(rec.observed_at)
        rec.reported_at = _aware(rec.reported_at)
        # 4. future-dated
        if rec.observed_at > now + timedelta(days=1):
            reject(rec, "FUTURE_DATE", f"observed_at {rec.observed_at.date()} is in the future", "observed_at")
            res.counts["future_dates"] += 1
            continue
        if rec.reported_at and rec.reported_at < rec.observed_at - timedelta(days=1):
            flags.append("REPORTED_BEFORE_OBSERVED")
        # 11. pathogen labels
        if rec.pathogen_id and known_pathogens is not None and rec.pathogen_id not in known_pathogens:
            reject(rec, "UNKNOWN_PATHOGEN", f"pathogen '{rec.pathogen_id}' is not in the pathogen registry", "pathogen")
            continue
        # 2. duplicates (batch and database)
        key = rec.source_record_id
        if key:
            if key in existing_keys:
                reject(rec, "DUPLICATE", f"record {key} was already ingested from this source", "source_record_id")
                res.counts["duplicates"] += 1
                continue
            if key in seen:
                prior = seen[key]
                if prior.pathogen_id != rec.pathogen_id:
                    reject(rec, "CONFLICTING_PATHOGEN", f"record {key} appears with pathogens {prior.pathogen_id} and {rec.pathogen_id}", "pathogen")
                    res.counts["conflicting_pathogen"] += 1
                else:
                    reject(rec, "DUPLICATE", f"record {key} appears more than once in this batch", "source_record_id")
                    res.counts["duplicates"] += 1
                continue
        # 6. coordinates
        if (rec.latitude is None) != (rec.longitude is None) or (
            rec.latitude is not None and not (-90 <= rec.latitude <= 90 and -180 <= rec.longitude <= 180)
        ) or (rec.latitude == 0 and rec.longitude == 0):
            flags.append("INVALID_COORDINATES")
            rec.latitude = rec.longitude = None
            res.counts["invalid_coordinates"] += 1
        if rec.latitude is None and (rec.site is None or rec.site.latitude is None):
            res.counts["missing_coordinates"] += 1
        if rec.geography_id and known_areas is not None and rec.geography_id not in known_areas:
            flags.append("UNKNOWN_GEOGRAPHY")
            rec.geography_id = None
        # 1. missing values — kept as NULL, never coerced to zero
        if rec.value is None:
            flags.append("MISSING_VALUE")
            res.counts["missing_values"] += 1
        # 5. units
        if rec.unit:
            rec.unit = rec.unit.strip()
            if rec.unit.lower() not in EXPECTED_UNITS.get(rec.observation_type, set()):
                flags.append("UNEXPECTED_UNIT")
                res.counts["unexpected_units"] += 1
        elif rec.value is not None:
            flags.append("MISSING_UNIT")
            res.counts["unexpected_units"] += 1
        # 7. ranges
        if rec.value is not None:
            lo_hi = RANGES.get((rec.unit or "").lower())
            if lo_hi and not (lo_hi[0] <= rec.value <= lo_hi[1]):
                reject(rec, "OUT_OF_RANGE", f"value {rec.value} outside {lo_hi} for unit {rec.unit}", "value")
                res.counts["out_of_range"] += 1
                continue
            if rec.value < 0 and (rec.observation_type in NON_NEGATIVE_TYPES or "copies" in (rec.unit or "").lower()):
                reject(rec, "OUT_OF_RANGE", f"negative value {rec.value} is impossible for {rec.observation_type}", "value")
                res.counts["out_of_range"] += 1
                continue
            if abs(rec.value) > 1e13:
                flags.append("EXTREME_VALUE")
                res.counts["extreme_values"] += 1
        # 12. denominators
        if rec.population_denominator is not None and rec.population_denominator <= 0:
            flags.append("INVALID_DENOMINATOR")
            rec.population_denominator = None
            res.counts["invalid_denominators"] += 1
        # privacy: small-cell suppression for aggregated clinical counts
        if rec.observation_type == "clinical":
            cc = rec.detail.get("case_count")
            if cc is not None and 0 < cc < min_group_size:
                rec.detail["suppressed"] = True
                rec.detail["case_count"] = None
                if rec.unit == "cases":
                    rec.value = None
                flags.append("SMALL_CELL_SUPPRESSED")
                res.counts["small_cells_suppressed"] += 1
        # 10. stale
        if rec.observed_at < now - timedelta(days=stale_after_days):
            flags.append("STALE")
            res.counts["stale"] += 1
        rec.quality_flags = sorted(set(flags))
        if key:
            seen[key] = rec
        res.accepted.append(rec)

    # 8. suspicious reporting gaps per series
    series: dict[tuple, list[datetime]] = defaultdict(list)
    for rec in res.accepted:
        series[(rec.observation_type, rec.pathogen_id, rec.site.code if rec.site else rec.geography_id)].append(rec.observed_at)
    for key, dates in series.items():
        dates = sorted(dates)
        if len(dates) < 4:
            continue
        gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
        typical = statistics.median(gaps) or 1
        big = [g for g in gaps if g > 2.5 * typical and g > 3]
        if big:
            res.counts["reporting_gaps"] += len(big)
            for rec in res.accepted:
                if (rec.observation_type, rec.pathogen_id, rec.site.code if rec.site else rec.geography_id) == key:
                    rec.quality_flags = sorted(set(rec.quality_flags) | {"SERIES_HAS_GAPS"})
    return res


def quality_status(received: int, accepted: int, counts: dict[str, int]) -> str:
    if received == 0 or accepted == 0:
        return "FAILED"
    rejected = received - accepted
    if rejected / received > 0.5:
        return "FAILED"
    review_keys = ("unexpected_units", "invalid_coordinates", "reporting_gaps", "conflicting_pathogen", "extreme_values", "invalid_denominators")
    if rejected / received > 0.02 or any(counts.get(k) for k in review_keys):
        return "REVIEW_REQUIRED"
    return "PASSED"
