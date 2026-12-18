"""CDC National Wastewater Surveillance System — public metric dataset (Socrata SODA API).

Verified dataset: ``2ew6-ywp6`` (NWSS Public SARS-CoV-2 Wastewater Metric Data). See docs/data-sources.md
for how the dataset id and columns were verified. Endpoint: ``{base}/resource/{dataset_id}.json``.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from app.core.config import get_settings
from app.ingestion.connectors.base import ConnectorMetadata, FetchResult, SurveillanceConnector
from app.ingestion.normalizers.common import clean, parse_date, parse_float, parse_int
from app.schemas.observation import CanonicalRecord, RecordError, SiteRef
from app.services.reference_data import STATE_BY_ABBR, STATE_BY_FIPS, STATE_BY_NAME

log = logging.getLogger("sentinel.cdc")

NWSS_METRIC_COLUMNS = [
    "wwtp_jurisdiction", "wwtp_id", "reporting_jurisdiction", "sample_location", "sample_location_specify", "key_plot_id",
    "county_names", "county_fips", "population_served", "date_start", "date_end", "ptc_15d", "detect_prop_15d", "percentile",
    "sampling_prior", "first_sample_date",
]
REQUIRED = ["wwtp_id", "key_plot_id", "date_end", "wwtp_jurisdiction"]


class CDCNWSSConnector(SurveillanceConnector):
    def __init__(self, dataset_id: str = "2ew6-ywp6", data_origin: str = "PUBLIC_API", is_synthetic: bool = False,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.dataset_id = dataset_id
        self.data_origin = data_origin
        self.is_synthetic = is_synthetic
        self.transport = transport
        self.base = get_settings().cdc_base_url.rstrip("/")

    def resource_url(self) -> str:
        return f"{self.base}/resource/{self.dataset_id}.json"

    def get_metadata(self) -> ConnectorMetadata:
        return ConnectorMetadata(
            key="cdc_nwss", name="CDC NWSS public wastewater metrics", source_kind="wastewater", data_origin=self.data_origin,
            homepage_url="https://www.cdc.gov/nwss/", license="https://www.usa.gov/government-works", update_frequency="Weekly (Fridays)",
            expected_columns=NWSS_METRIC_COLUMNS,
            notes="value = percentile of the site's own history; ptc_15d and detect_prop_15d stored as metadata.",
        )

    async def fetch(self, config: dict[str, Any]) -> FetchResult:
        page_size = int(config.get("page_size", 50000))
        max_pages = int(config.get("max_pages", 4))
        where = []
        if config.get("since_date_end"):
            where.append(f"date_end > '{config['since_date_end']}'")
        if config.get("jurisdictions"):
            quoted = ",".join("'" + j.replace("'", "") + "'" for j in config["jurisdictions"])
            where.append(f"wwtp_jurisdiction in ({quoted})")
        headers = {"Accept": "application/json"}
        token = get_settings().socrata_app_token
        if token:
            headers["X-App-Token"] = token
        rows: list[dict[str, Any]] = []
        pages = 0
        timeout = httpx.Timeout(60.0, connect=15.0)
        async with httpx.AsyncClient(timeout=timeout, headers=headers, transport=self.transport) as client:
            for page in range(max_pages):
                params = {"$limit": page_size, "$offset": page * page_size, "$order": ":id"}
                if where:
                    params["$where"] = " AND ".join(where)
                resp = await self._get_with_retry(client, params)
                batch = resp.json()
                if not isinstance(batch, list):
                    raise ValueError("Unexpected response shape from Socrata (expected a JSON array)")
                rows.extend(batch)
                pages += 1
                if len(batch) < page_size:
                    break
        return FetchResult(rows=rows, provenance_url=self.resource_url(), pages=pages,
                           params={"where": where, "page_size": page_size, "dataset_id": self.dataset_id})

    async def _get_with_retry(self, client: httpx.AsyncClient, params: dict, attempts: int = 3) -> httpx.Response:
        delay = 2.0
        for i in range(attempts):
            try:
                resp = await client.get(self.resource_url(), params=params)
                if resp.status_code in (429, 500, 502, 503, 504) and i < attempts - 1:
                    await asyncio.sleep(delay)
                    delay *= 2
                    continue
                resp.raise_for_status()
                return resp
            except (httpx.TransportError, httpx.TimeoutException):
                if i == attempts - 1:
                    raise
                await asyncio.sleep(delay)
                delay *= 2
        raise RuntimeError("unreachable")

    def normalize(self, raw_data: FetchResult) -> tuple[list[CanonicalRecord], list[RecordError]]:
        records, errors = [], []
        url = raw_data.provenance_url or self.resource_url()
        for i, row in enumerate(raw_data.rows, start=1):
            missing = [c for c in REQUIRED if clean(row.get(c)) is None]
            if missing:
                errors.append(RecordError(row_number=i, field=",".join(missing), code="SCHEMA_ERROR",
                                          message=f"missing required column(s): {', '.join(missing)}", raw=row))
                continue
            records.append(self._normalize_row(i, row, url))
        return records, errors

    def _normalize_row(self, i: int, row: dict, url: str) -> CanonicalRecord:
        juris = str(clean(row.get("wwtp_jurisdiction"))).strip()
        state = STATE_BY_ABBR.get(juris.upper()) or STATE_BY_NAME.get(juris.lower())
        flags: list[str] = []
        fips_raw = clean(row.get("county_fips"))
        fips = str(fips_raw).split(",")[0].strip().zfill(5) if fips_raw else None
        if fips and not state:
            state = STATE_BY_FIPS.get(fips[:2])
        geography = f"US-{fips}" if fips else (f"US-{state[0]}" if state else None)
        lat = lon = None
        precision = "unknown"
        if state:
            lat, lon = state[3], state[4]
            precision = "state_centroid"
            flags.append("COORDINATE_STATE_CENTROID")
        if fips_raw and "," in str(fips_raw):
            flags.append("MULTI_COUNTY_SEWERSHED")
        wwtp = str(clean(row.get("wwtp_id")))
        plot = str(clean(row.get("key_plot_id")))
        date_end = parse_date(row.get("date_end"))
        pop = parse_float(row.get("population_served"))
        site = SiteRef(code=f"nwss:{plot}", name=f"NWSS sewershed {wwtp} ({juris}) — {clean(row.get('sample_location')) or 'sample'}",
                       site_type="wastewater_plant", latitude=lat, longitude=lon, coordinate_precision=precision,
                       population_served=int(pop) if pop else None, geographic_area_id=geography)
        return CanonicalRecord(
            row_number=i, observation_type="wastewater", pathogen_id="sars-cov-2",
            source_record_id=f"{wwtp}:{plot}:{date_end.date().isoformat() if date_end else 'na'}",
            observed_at=date_end, reported_at=None, geography_id=geography, latitude=lat, longitude=lon,
            value=parse_float(row.get("percentile")), unit="percentile_of_site_history", population_denominator=pop,
            metadata={
                "dataset_id": self.dataset_id, "wwtp_id": wwtp, "key_plot_id": plot, "county_names": clean(row.get("county_names")),
                "county_fips": clean(row.get("county_fips")), "reporting_jurisdiction": clean(row.get("reporting_jurisdiction")),
                "sample_location": clean(row.get("sample_location")), "sample_location_specify": clean(row.get("sample_location_specify")),
                "date_start": clean(row.get("date_start")), "ptc_15d": parse_float(row.get("ptc_15d")),
                "detect_prop_15d": parse_float(row.get("detect_prop_15d")), "sampling_prior": clean(row.get("sampling_prior")),
                "first_sample_date": clean(row.get("first_sample_date")), "metric": "percentile",
            },
            quality_flags=flags, is_synthetic=self.is_synthetic, data_origin=self.data_origin, provenance_url=url, site=site,
            detail={"sample_type": clean(row.get("sample_location")), "metric_name": "percentile",
                    "normalization_method": None, "reporting_jurisdiction": clean(row.get("reporting_jurisdiction"))},
            raw=row,
        )


def county_area_for(fips: str, county_names: str | None) -> tuple[str, str, str | None]:
    """Return (area_id, name, parent_state_area_id) for a US county FIPS code."""
    state = STATE_BY_FIPS.get(fips[:2])
    name = (county_names.split(",")[0].strip() + " County") if county_names else f"County {fips}"
    if state:
        name = f"{name}, {state[0]}"
    return f"US-{fips}", name, (f"US-{state[0]}" if state else None)


_ = parse_int  # re-exported helper for importers
