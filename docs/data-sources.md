# Data sources

Every observation stored by OneHealth Sentinel carries `source_id`, `source_record_id`,
`provenance_url`, `data_origin` (`PUBLIC_API`, `FILE_IMPORT`, `USER_UPLOAD`, `SIMULATED`)
and `is_synthetic`. Synthetic data is never shown without a synthetic badge.

| Connector | Status | Mode |
|---|---|---|
| CDC NWSS wastewater metrics | Implemented | Live SODA API (paginated) **or** CDC CSV export import |
| CSV / JSON upload | Implemented | Drag-and-drop, column mapping, preview, confirm, rollback |
| Synthetic scenario generator | Implemented | 10 scenario types with ground-truth labels |
| WOAH WAHIS | Implemented as file import | CSV/JSON exported by the user from WAHIS |
| WHO GLASS | Implemented as file import | Aggregated AMR indicator CSV |
| NCBI Pathogen Detection | Implemented as file import | Metadata TSV/CSV downloaded with NCBI tooling |
| India IDSP | Implemented as document register | Manual entry of public weekly outbreak reports / notices |

## CDC National Wastewater Surveillance System (NWSS)

**What was verified, and how.** The build environment cannot reach `data.cdc.gov`
(blocked by the network policy), so the dataset was verified through the federal
catalogue and a published analysis that reads it:

* Dataset `2ew6-ywp6` — *NWSS Public SARS-CoV-2 Wastewater Metric Data*.
  Columns used by public analyses of this dataset: `wwtp_jurisdiction`, `wwtp_id`,
  `reporting_jurisdiction`, `sample_location`, `sample_location_specify`, `key_plot_id`,
  `county_names`, `county_fips`, `population_served`, `date_start`, `date_end`, `ptc_15d`,
  `detect_prop_15d`, `percentile`, `sampling_prior`, `first_sample_date`.
  (Source: <https://gist.github.com/gadenbuie/80489369a017c2621e5039e8c20b5879>, which
  reads `https://data.cdc.gov/resource/2ew6-ywp6.csv`.)
* Related datasets listed in catalog.data.gov with weekly (`R/P1W`, Fridays) updates and
  licence <https://www.usa.gov/government-works>:
  `j9g8-acpt` (*CDC Wastewater Data for SARS-CoV-2*) and `atcp-73re`
  (*Wastewater Viral Activity Level for SARS-CoV-2, Influenza A and RSV*). Their column
  lists could not be verified, so they are configured as **disabled** entries until a
  user inspects them.

**API used.** The standard Socrata SODA resource endpoint
`https://data.cdc.gov/resource/{dataset_id}.json` with `$limit`, `$offset`, `$order` and
`$where` parameters. An optional `SOCRATA_APP_TOKEN` is sent as `X-App-Token`.

**Behaviour.**

* Pagination with `$limit=50000` pages ordered by `:id`, bounded by `max_pages`.
* Incremental sync: `$where=date_end > '<last successful date_end>'`.
* Respects the weekly cadence: a sync is skipped (status `SKIPPED_NOT_DUE`) if the last
  successful sync is less than `min_sync_interval_hours` old (default 24 h) unless forced.
* Pathogen: SARS-CoV-2 for this dataset.
* Value: `percentile` (unit `percentile_of_site_history`); `ptc_15d` and
  `detect_prop_15d` are kept as source-specific metadata.
* Missing vs zero: an empty `percentile` is stored as `value = NULL` with the quality
  flag `MISSING_VALUE`; `0` is stored as `0`.
* Geography: `county_fips` → county geographic area (first FIPS when several);
  coordinates fall back to the centroid of `wwtp_jurisdiction` (state) and are flagged
  `COORDINATE_STATE_CENTROID` so the map never implies false precision.
* Duplicate prevention: `(source_id, source_record_id)` unique, where
  `source_record_id = "{wwtp_id}:{key_plot_id}:{date_end}"`.
* Every run writes an `ingestion_runs` row, `ingestion_errors` for rejected rows,
  and a `quality_assessments` record.

**Offline fallback.** `datasets/samples/cdc_nwss_metric_format_example.csv` has the exact
column layout of `2ew6-ywp6`, but **its values are synthetic** (it is a format example, not
CDC data) and it is imported with `is_synthetic=true`. To use real data offline, download
the CSV from data.cdc.gov and import it on the Data Observatory page with the
"CDC NWSS CSV export" importer; those rows are stored with `data_origin=FILE_IMPORT` and
`is_synthetic=false`.

## WOAH WAHIS

WAHIS has no documented public API, so none is assumed. Users export event tables from
<https://wahis.woah.org/> and import them. Expected columns (template in
`datasets/samples/animal_health_template.csv`): `report_id, disease, species, country,
region, latitude, longitude, event_start_date, report_date, outbreak_status, cases,
source_url`.

## WHO GLASS

Only publicly published aggregated indicators are supported (template
`datasets/samples/amr_glass_template.csv`): `country, year, organism, antimicrobial,
indicator, value, unit, source_url`. Restricted country-owned raw data is out of scope.

## NCBI Pathogen Detection

Metadata exported from <https://www.ncbi.nlm.nih.gov/pathogens/> (Isolates Browser
download or `datasets` CLI). Template `datasets/samples/genomic_metadata_template.csv`:
`assembly_accession, biosample, organism, collection_date, country, lat_lon, isolation_source,
amr_genotypes, snp_cluster, source_url`. Nothing is downloaded on startup. The genomic agent
never infers transmission from shared clusters.

## India IDSP

IDSP publishes weekly outbreak PDFs and notices at <https://idsp.mohfw.gov.in/>; the
operational reporting portal is login-protected and is never scraped. The platform keeps a
**document register**: a user records a publication (title, week, URL, state, disease,
reported cases) which becomes a `REPORT` observation with full attribution.

## Synthetic scenario generator

See `backend/app/ingestion/connectors/synthetic.py`. Scenarios: normal seasonal,
isolated environmental anomaly, clinical trend, animal incident, multi-source correlated
event, environmental false positive, missing periods, delayed reporting, sensor error,
conflicting geography. Parameters: start date, area, pathogen, baseline, magnitude,
duration, spread, reporting delay, noise, seed. Every record: `is_synthetic=true`,
`data_origin="SIMULATED"`, plus a `scenario_id` and ground-truth `event_window` in metadata.
