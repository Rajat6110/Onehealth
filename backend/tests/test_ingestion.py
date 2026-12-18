import io
import json
import os
from datetime import datetime, timedelta, timezone

import httpx

from app.ingestion.connectors.cdc_nwss import CDCNWSSConnector
from app.ingestion.connectors.synthetic import generate
from app.ingestion.validators.records import validate_records
from app.models import DataSource, IngestionRun, SurveillanceObservation
from app.schemas.observation import CanonicalRecord
from app.services.sources import sync_cdc

SAMPLES = os.path.join(os.path.dirname(__file__), "..", "..", "datasets", "samples")


def cdc_row(i, date_end, percentile="55.5", plant="1001"):
    return {"wwtp_jurisdiction": "CA", "wwtp_id": plant, "reporting_jurisdiction": "California", "sample_location": "Treatment plant",
            "key_plot_id": f"CA_{plant}_Treatment plant_raw wastewater", "county_names": "Los Angeles", "county_fips": "06037",
            "population_served": "250000", "date_start": "2026-01-01", "date_end": date_end, "ptc_15d": "12.0",
            "detect_prop_15d": "100", "percentile": percentile, "first_sample_date": "2022-01-01"}


def mock_transport(pages):
    calls = []

    def handler(request: httpx.Request):
        calls.append(dict(request.url.params))
        offset = int(request.url.params["$offset"])
        size = int(request.url.params["$limit"])
        idx = offset // size
        return httpx.Response(200, json=pages[idx] if idx < len(pages) else [])

    return httpx.MockTransport(handler), calls


def test_cdc_connector_paginates_and_normalizes():
    page1 = [cdc_row(i, f"2026-01-{i + 1:02d}T00:00:00.000") for i in range(2)]
    page2 = [cdc_row(9, "2026-01-20T00:00:00.000", percentile="")]
    transport, calls = mock_transport([page1, page2])
    conn = CDCNWSSConnector(transport=transport)
    import asyncio

    fetched = asyncio.run(conn.fetch({"page_size": 2, "max_pages": 5}))
    assert len(fetched.rows) == 3 and fetched.pages == 2
    assert calls[0]["$order"] == ":id" and calls[1]["$offset"] == "2"
    records, errors = conn.normalize(fetched)
    assert not errors
    rec = records[0]
    assert rec.observation_type == "wastewater" and rec.pathogen_id == "sars-cov-2"
    assert rec.geography_id == "US-06037" and "COORDINATE_STATE_CENTROID" in rec.quality_flags
    assert rec.unit == "percentile_of_site_history" and rec.value == 55.5
    assert records[2].value is None  # empty percentile is missing, not zero


def test_missing_is_not_zero():
    recs = [CanonicalRecord(observation_type="wastewater", source_record_id="a", observed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                            value=None, unit="copies/L", data_origin="USER_UPLOAD"),
            CanonicalRecord(observation_type="wastewater", source_record_id="b", observed_at=datetime(2026, 1, 8, tzinfo=timezone.utc),
                            value=0.0, unit="copies/L", data_origin="USER_UPLOAD")]
    res = validate_records(recs)
    assert res.accepted[0].value is None and "MISSING_VALUE" in res.accepted[0].quality_flags
    assert res.accepted[1].value == 0.0 and "MISSING_VALUE" not in res.accepted[1].quality_flags


def test_validation_rejects_future_duplicates_and_ranges():
    now = datetime.now(timezone.utc)
    base = dict(observation_type="clinical", unit="cases", data_origin="USER_UPLOAD", pathogen_id="influenza-a")
    recs = [
        CanonicalRecord(source_record_id="1", observed_at=now - timedelta(days=7), value=10, **base),
        CanonicalRecord(source_record_id="1", observed_at=now - timedelta(days=7), value=10, **base),
        CanonicalRecord(source_record_id="2", observed_at=now + timedelta(days=30), value=10, **base),
        CanonicalRecord(source_record_id="3", observed_at=now - timedelta(days=7), value=-4, **base),
        CanonicalRecord(source_record_id="4", observed_at=None, value=3, **base),
        CanonicalRecord(source_record_id="5", observed_at=now - timedelta(days=7), value=12, latitude=200, longitude=10, **base),
        CanonicalRecord(source_record_id="6", observed_at=now - timedelta(days=7), value=3, detail={"case_count": 3}, **base),
        CanonicalRecord(source_record_id="7", observed_at=now - timedelta(days=7), value=9, population_denominator=-1, **base),
    ]
    res = validate_records(recs, existing_keys={"9"}, min_group_size=5)
    codes = sorted(e.code for e in res.errors)
    assert codes == ["DUPLICATE", "FUTURE_DATE", "INVALID_DATE", "OUT_OF_RANGE"]
    by_id = {r.source_record_id: r for r in res.accepted}
    assert "INVALID_COORDINATES" in by_id["5"].quality_flags and by_id["5"].latitude is None
    assert by_id["6"].value is None and "SMALL_CELL_SUPPRESSED" in by_id["6"].quality_flags
    assert by_id["7"].population_denominator is None and "INVALID_DENOMINATOR" in by_id["7"].quality_flags


def test_cdc_sync_persists_dedupes_and_respects_cadence(db):
    src = db.query(DataSource).filter_by(key="cdc_nwss_metrics").first()
    transport, _ = mock_transport([[cdc_row(1, "2026-01-03T00:00:00.000"), cdc_row(2, "2026-01-10T00:00:00.000")]])
    run = sync_cdc(db, src, transport=transport)
    assert run.status == "SUCCEEDED" and run.records_accepted == 2
    obs = db.query(SurveillanceObservation).filter_by(source_id=src.id).all()
    assert all(o.data_origin == "PUBLIC_API" and not o.is_synthetic and o.provenance_url.endswith("2ew6-ywp6.json") for o in obs)
    assert obs[0].wastewater is not None
    skipped = sync_cdc(db, src, transport=transport)
    assert skipped.status == "SKIPPED_NOT_DUE"
    transport2, calls = mock_transport([[cdc_row(1, "2026-01-03T00:00:00.000"), cdc_row(3, "2026-01-17T00:00:00.000")]])
    again = sync_cdc(db, src, force=True, transport=transport2)
    assert again.records_accepted == 1 and again.records_rejected == 1  # the repeated week is a duplicate
    assert "date_end > '2026-01-10'" in calls[0]["$where"]


def test_cdc_sync_failure_is_logged(db):
    src = db.query(DataSource).filter_by(key="cdc_nwss_metrics").first()
    transport = httpx.MockTransport(lambda r: httpx.Response(404, json={"message": "not found"}))
    run = sync_cdc(db, src, transport=transport)
    assert run.status == "FAILED" and "Fetch failed" in run.error_message
    db.refresh(src)
    assert src.last_error


def _upload(client, headers, source_key, path, **form):
    sources = client.get("/api/v1/sources", headers=headers).json()
    sid = next(s["id"] for s in sources if s["key"] == source_key)
    with open(path, "rb") as f:
        content = f.read()
    data = {"source_id": sid, **{k: (json.dumps(v) if isinstance(v, dict) else str(v)) for k, v in form.items()}}
    r = client.post("/api/v1/ingestion/uploads/preview", headers=headers, data=data, files={"file": (os.path.basename(path), content)})
    return r, content


def test_cdc_csv_fallback_import(client, analyst_headers):
    r, content = _upload(client, analyst_headers, "cdc_nwss_csv", os.path.join(SAMPLES, "cdc_nwss_metric_format_example.csv"), is_synthetic=True)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["row_count"] == 120 and len(p["preview"]) == 20
    assert p["validation"]["missing_values"] == 2
    c = client.post(f"/api/v1/ingestion/uploads/{p['preview_id']}/confirm", headers=analyst_headers, files={"file": ("x.csv", content)})
    assert c.status_code == 200, c.text
    assert c.json()["records_accepted"] == 120
    obs = client.get("/api/v1/observations?observation_type=wastewater&page_size=5", headers=analyst_headers).json()
    assert obs["total"] == 120 and all(o["is_synthetic"] for o in obs["items"])
    assert obs["items"][0]["data_origin"] == "FILE_IMPORT"


def test_generic_upload_mapping_duplicates_and_rollback(client, analyst_headers, tmp_path):
    csv_text = "record_id,date,pathogen,geography,site_code,case_count,unit\n" \
               "R1,2026-01-03,Influenza A,SYN-D01,H1,20,cases\nR2,2026-01-10,Influenza A,SYN-D01,H1,25,cases\n" \
               "R2,2026-01-10,Influenza A,SYN-D01,H1,25,cases\nR3,not-a-date,Influenza A,SYN-D01,H1,25,cases\n"
    p = tmp_path / "clinical.csv"
    p.write_text(csv_text)
    r, content = _upload(client, analyst_headers, "user_upload", str(p), kind="clinical")
    body = r.json()
    assert body["mapping"]["observed_at"] == "date" and body["mapping"]["case_count"] == "case_count"
    assert body["validation"]["accepted"] == 2 and body["validation"]["duplicates"] == 1
    c = client.post(f"/api/v1/ingestion/uploads/{body['preview_id']}/confirm", headers=analyst_headers, files={"file": ("clinical.csv", content)}).json()
    assert c["records_accepted"] == 2 and c["records_rejected"] == 2
    errs = client.get(f"/api/v1/ingestion/{c['id']}/errors.csv", headers=analyst_headers)
    assert "INVALID_DATE" in errs.text and "DUPLICATE" in errs.text
    rb = client.post(f"/api/v1/ingestion/{c['id']}/rollback", headers=analyst_headers).json()
    assert rb["observations_retracted"] == 2
    assert client.get("/api/v1/observations?observation_type=clinical", headers=analyst_headers).json()["total"] == 0


def test_upload_rejects_pii_and_changed_file(client, analyst_headers, tmp_path):
    p = tmp_path / "pii.csv"
    p.write_text("patient_name,date,cases\nJane,2026-01-01,1\n")
    r, _ = _upload(client, analyst_headers, "user_upload", str(p), kind="clinical")
    assert r.status_code == 422 and r.json()["error"]["code"] == "pii_detected"
    p2 = tmp_path / "ok.csv"
    p2.write_text("date,value,unit,geography\n2026-01-01,5,cases,SYN-D01\n")
    r, _ = _upload(client, analyst_headers, "user_upload", str(p2), kind="clinical")
    pid = r.json()["preview_id"]
    c = client.post(f"/api/v1/ingestion/uploads/{pid}/confirm", headers=analyst_headers, files={"file": ("ok.csv", b"date,value\n2026-01-02,9\n")})
    assert c.status_code == 409 and c.json()["error"]["code"] == "file_changed"


def test_viewer_cannot_upload(client, viewer_headers):
    r = client.post("/api/v1/ingestion/uploads/preview", headers=viewer_headers, data={"source_id": "x"}, files={"file": ("a.csv", b"a\n1\n")})
    assert r.status_code == 403


def test_synthetic_generator_labels_everything():
    out = generate()
    assert out.records and all(r.is_synthetic and r.data_origin == "SIMULATED" for r in out.records)
    assert {"multi_source_correlated", "environmental_false_positive", "sensor_error"} <= {g["scenario"] for g in out.ground_truth}
    again = generate()
    assert [r.value for r in again.records[:50]] == [r.value for r in out.records[:50]]  # deterministic per seed


def test_synthetic_load_and_observation_detail(client, analyst_headers, db):
    r = client.post("/api/v1/ingestion/synthetic", headers=analyst_headers, json={"weeks": 60})
    assert r.status_code == 200, r.text
    assert r.json()["records_accepted"] > 1000 and r.json()["candidate_sites_added"] == 18
    lst = client.get("/api/v1/observations?observation_type=wastewater&geography_id=SYN&page_size=1", headers=analyst_headers).json()
    oid = lst["items"][0]["id"]
    d = client.get(f"/api/v1/observations/{oid}", headers=analyst_headers).json()
    assert d["is_synthetic"] and d["related_same_series"] and d["related_nearby"]
    geo = client.get("/api/v1/observations/geojson", headers=analyst_headers).json()
    assert geo["features"] and all(f["properties"]["is_synthetic"] for f in geo["features"])
    runs = client.get("/api/v1/ingestion", headers=analyst_headers).json()
    assert runs["items"][0]["quality"]["status"] in ("PASSED", "REVIEW_REQUIRED")
    assert db.query(IngestionRun).count() >= 1


def test_source_disable_and_sync_guard(client, analyst_headers):
    sources = client.get("/api/v1/sources", headers=analyst_headers).json()
    wval = next(s for s in sources if s["key"] == "cdc_nwss_wval")
    assert wval["status"] == "DISABLED"
    assert client.post(f"/api/v1/sources/{wval['id']}/enable", headers=analyst_headers).status_code == 409
    wahis = next(s for s in sources if s["key"] == "woah_wahis")
    assert wahis["status"] == "UNCONFIGURED"  # never shown as connected before a successful import
    assert client.post(f"/api/v1/sources/{wahis['id']}/sync", headers=analyst_headers).status_code == 409
    _ = io
