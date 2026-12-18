"""CSV / TSV / JSON / GeoJSON import with column mapping.

Used by the generic upload connector and by the WAHIS, GLASS, NCBI and CDC-CSV importers, which are
file-based because those sources publish downloadable exports rather than documented public APIs.
"""
from __future__ import annotations

import io
import json
from typing import Any

import pandas as pd

from app.ingestion.normalizers.common import clean, map_pathogen, parse_date, parse_float, parse_int
from app.schemas.observation import CanonicalRecord, RecordError, SiteRef

COMMON_FIELDS = ["source_record_id", "observed_at", "reported_at", "pathogen", "geography", "latitude", "longitude", "value",
                 "unit", "population_denominator", "site_code", "site_name", "site_type", "provenance_url"]
KIND_FIELDS: dict[str, list[str]] = {
    "clinical": ["case_count", "test_count", "facility_type"],
    "wastewater": ["sample_type", "normalization_method", "concentration"],
    "animal": ["species", "outbreak_status", "cases", "deaths", "official_report_id"],
    "environmental": ["matrix", "method"],
    "genomic": ["accession", "lineage", "snp_cluster", "amr_genotypes", "isolation_source"],
    "amr": ["antimicrobial", "indicator"],
    "report": ["title", "reporting_week"],
}
REQUIRED_FIELDS = {"observed_at"}
OBS_TYPE = {"clinical": "clinical", "wastewater": "wastewater", "animal": "animal", "environmental": "environmental",
            "genomic": "genomic", "amr": "amr", "report": "report"}
DEFAULT_UNITS = {"clinical": "cases", "animal": "cases", "genomic": "isolates", "amr": "percent_resistant", "report": "cases"}

ALIASES: dict[str, list[str]] = {
    "source_record_id": ["record_id", "id", "report_id", "event_id", "sample_id", "assembly_accession", "biosample"],
    "observed_at": ["date", "observed_at", "collection_date", "sample_date", "event_start_date", "week_ending", "date_end", "period_end", "year"],
    "reported_at": ["report_date", "reported_at", "reporting_date", "publication_date"],
    "pathogen": ["pathogen", "disease", "organism", "pathogen_name", "target"],
    "geography": ["geography", "geography_id", "area", "district", "county", "region", "country", "state", "location_name"],
    "latitude": ["latitude", "lat"], "longitude": ["longitude", "lon", "lng", "long"],
    "value": ["value", "count", "cases", "concentration", "measurement", "result"],
    "unit": ["unit", "units"], "population_denominator": ["population", "population_served", "population_denominator"],
    "site_code": ["site_code", "site_id", "facility_id", "wwtp_id", "station_id"],
    "site_name": ["site_name", "facility_name", "station_name"], "site_type": ["site_type", "facility_type_code"],
    "provenance_url": ["source_url", "url", "provenance_url"],
    "case_count": ["case_count", "cases"], "test_count": ["test_count", "tests"], "facility_type": ["facility_type"],
    "sample_type": ["sample_type", "sample_location"], "normalization_method": ["normalization", "normalization_method"],
    "concentration": ["concentration", "pcr_conc_lin"], "species": ["species", "host", "animal_species"],
    "outbreak_status": ["outbreak_status", "status"], "cases": ["cases", "animals_affected"], "deaths": ["deaths"],
    "official_report_id": ["report_id", "official_report_id"], "matrix": ["matrix", "medium"], "method": ["method", "assay"],
    "accession": ["assembly_accession", "accession"], "lineage": ["lineage", "serovar", "clade"], "snp_cluster": ["snp_cluster", "cluster"],
    "amr_genotypes": ["amr_genotypes", "amr_genes"], "isolation_source": ["isolation_source"],
    "antimicrobial": ["antimicrobial", "antibiotic", "drug"], "indicator": ["indicator"], "title": ["title"], "reporting_week": ["week", "reporting_week"],
}
SPECIES_ALIASES = {"poultry": "poultry", "chicken": "poultry", "birds (domestic)": "poultry", "cattle": "cattle", "cow": "cattle",
                   "dairy cattle": "cattle", "swine": "swine", "pig": "swine", "pigs": "swine", "wild birds": "wild-birds",
                   "wild bird": "wild-birds", "dog": "dogs", "dogs": "dogs", "rodent": "rodents", "rodents": "rodents"}


class FileParseError(ValueError):
    pass


def parse_file(content: bytes, filename: str) -> pd.DataFrame:
    name = filename.lower()
    try:
        if name.endswith((".csv", ".txt")):
            df = pd.read_csv(io.BytesIO(content), dtype=str, keep_default_na=False)
        elif name.endswith(".tsv"):
            df = pd.read_csv(io.BytesIO(content), sep="\t", dtype=str, keep_default_na=False)
        elif name.endswith(".geojson") or name.endswith(".json"):
            data = json.loads(content.decode("utf-8"))
            if isinstance(data, dict) and data.get("type") == "FeatureCollection":
                rows = []
                for f in data.get("features", []):
                    props = dict(f.get("properties") or {})
                    geom = f.get("geometry") or {}
                    if geom.get("type") == "Point" and len(geom.get("coordinates", [])) >= 2:
                        props.setdefault("longitude", geom["coordinates"][0])
                        props.setdefault("latitude", geom["coordinates"][1])
                    rows.append(props)
                df = pd.DataFrame(rows, dtype=str)
            elif isinstance(data, list):
                df = pd.DataFrame(data, dtype=str)
            elif isinstance(data, dict) and isinstance(data.get("records"), list):
                df = pd.DataFrame(data["records"], dtype=str)
            else:
                raise FileParseError("JSON must be an array of records, {\"records\": [...]}, or a GeoJSON FeatureCollection")
        else:
            raise FileParseError("Unsupported file type; use .csv, .tsv, .json or .geojson")
    except FileParseError:
        raise
    except Exception as exc:
        raise FileParseError(f"Could not parse file: {exc}") from exc
    df.columns = [str(c).strip() for c in df.columns]
    return df.fillna("")


def suggest_mapping(columns: list[str], kind: str) -> dict[str, str | None]:
    lower = {c.lower().strip(): c for c in columns}
    fields = COMMON_FIELDS + KIND_FIELDS.get(kind, [])
    mapping: dict[str, str | None] = {}
    used: set[str] = set()
    for f in fields:
        chosen = None
        for cand in [f] + ALIASES.get(f, []):
            if cand in lower and lower[cand] not in used:
                chosen = lower[cand]
                break
        mapping[f] = chosen
        if chosen and f not in ("value",):
            used.add(chosen)
    return mapping


def normalize_upload(df: pd.DataFrame, kind: str, mapping: dict[str, str | None], *, data_origin: str, is_synthetic: bool,
                     area_lookup: dict[str, str], provenance_url: str | None, default_pathogen: str | None = None,
                     source_key: str = "upload") -> tuple[list[CanonicalRecord], list[RecordError]]:
    if kind not in KIND_FIELDS:
        raise FileParseError(f"Unknown observation kind '{kind}'")
    missing = [f for f in REQUIRED_FIELDS if not mapping.get(f)]
    if missing:
        raise FileParseError(f"Required field(s) not mapped: {', '.join(missing)}")
    bad = [c for c in mapping.values() if c and c not in df.columns]
    if bad:
        raise FileParseError(f"Mapped column(s) not found in file: {', '.join(bad)}")
    records: list[CanonicalRecord] = []
    errors: list[RecordError] = []
    for i, row in enumerate(df.to_dict(orient="records"), start=1):
        def g(field: str, row: dict = row) -> Any:
            col = mapping.get(field)
            return clean(row.get(col)) if col else None

        try:
            records.append(_row_to_record(i, row, g, kind, data_origin, is_synthetic, area_lookup, provenance_url, default_pathogen, source_key))
        except ValueError as exc:
            errors.append(RecordError(row_number=i, field=None, code="SCHEMA_ERROR", message=str(exc), raw=row))
    return records, errors


def _resolve_area(raw: str | None, area_lookup: dict[str, str]) -> str | None:
    if not raw:
        return None
    key = str(raw).strip()
    return area_lookup.get(key) or area_lookup.get(key.lower())


def _row_to_record(i, row, g, kind, data_origin, is_synthetic, area_lookup, provenance_url, default_pathogen, source_key) -> CanonicalRecord:
    observed_raw = g("observed_at")
    observed = parse_date(f"{observed_raw}-12-31" if observed_raw and str(observed_raw).isdigit() and len(str(observed_raw)) == 4 else observed_raw)
    lat, lon = parse_float(g("latitude")), parse_float(g("longitude"))
    area = _resolve_area(g("geography"), area_lookup)
    flags = []
    if g("geography") and not area:
        flags.append("UNRESOLVED_GEOGRAPHY")
    pathogen = map_pathogen(g("pathogen")) or default_pathogen
    value = parse_float(g("value"))
    detail: dict[str, Any] = {}
    meta: dict[str, Any] = {"source_columns": list(row.keys())[:40]}
    if kind == "clinical":
        detail = {"case_count": parse_int(g("case_count")), "test_count": parse_int(g("test_count")), "facility_type": g("facility_type")}
        if value is None and detail["case_count"] is not None:
            value = float(detail["case_count"])
        if detail["case_count"] and detail["test_count"]:
            detail["positivity"] = round(100 * detail["case_count"] / detail["test_count"], 3)
    elif kind == "wastewater":
        detail = {"sample_type": g("sample_type"), "normalization_method": g("normalization_method"), "concentration": parse_float(g("concentration"))}
        if value is None and detail["concentration"] is not None:
            value = detail["concentration"]
    elif kind == "animal":
        sp = g("species")
        detail = {"species_id": SPECIES_ALIASES.get(str(sp).lower()) if sp else None, "outbreak_status": g("outbreak_status"),
                  "cases": parse_int(g("cases")), "deaths": parse_int(g("deaths")), "official_report_id": g("official_report_id")}
        meta["species_label"] = sp
        if value is None and detail["cases"] is not None:
            value = float(detail["cases"])
    elif kind == "environmental":
        detail = {"matrix": g("matrix"), "method": g("method")}
    elif kind == "genomic":
        genes = g("amr_genotypes")
        detail = {"accession": g("accession"), "lineage": g("lineage"), "snp_cluster": g("snp_cluster"),
                  "amr_genotypes": [x.strip() for x in str(genes).replace(";", ",").split(",") if x.strip()] if genes else [],
                  "isolation_source": g("isolation_source")}
        if value is None:
            value = 1.0
        if lat is None and row.get("lat_lon"):
            parts = str(row["lat_lon"]).replace("N", "").replace("E", "").split()
            if len(parts) >= 2:
                lat, lon = parse_float(parts[0]), parse_float(parts[1])
    elif kind == "amr":
        meta.update({"antimicrobial": g("antimicrobial"), "indicator": g("indicator")})
    elif kind == "report":
        meta.update({"title": g("title"), "reporting_week": g("reporting_week")})
    site = None
    if g("site_code"):
        site = SiteRef(code=str(g("site_code")), name=str(g("site_name") or g("site_code")), site_type=str(g("site_type") or _default_site_type(kind)),
                       latitude=lat, longitude=lon, geographic_area_id=area)
    record_id = g("source_record_id")
    if not record_id:
        parts = [kind, str(g("site_code") or g("geography") or ""), str(pathogen or ""), observed.date().isoformat() if observed else str(observed_raw)]
        if kind == "genomic" and detail.get("accession"):
            parts.append(detail["accession"])
        record_id = ":".join(parts)
    return CanonicalRecord(
        row_number=i, observation_type=OBS_TYPE[kind], pathogen_id=pathogen, source_record_id=f"{source_key}:{record_id}",
        observed_at=observed, reported_at=parse_date(g("reported_at")), geography_id=area, latitude=lat, longitude=lon,
        value=value, unit=g("unit") or DEFAULT_UNITS.get(kind), population_denominator=parse_float(g("population_denominator")),
        metadata=meta, quality_flags=flags, is_synthetic=is_synthetic, data_origin=data_origin,
        provenance_url=g("provenance_url") or provenance_url, site=site, detail=detail, raw=row,
    )


def _default_site_type(kind: str) -> str:
    return {"clinical": "hospital", "wastewater": "wastewater_plant", "animal": "veterinary", "environmental": "environmental_station",
            "genomic": "laboratory", "amr": "laboratory", "report": "authority"}[kind]


IMPORTER_PRESETS: dict[str, dict[str, Any]] = {
    # source key → (kind, data_origin, fixed mapping overrides)
    "woah_wahis": {"kind": "animal"},
    "who_glass": {"kind": "amr"},
    "ncbi_pathogens": {"kind": "genomic"},
    "idsp_reports": {"kind": "report"},
    "user_upload": {"kind": None},
}
