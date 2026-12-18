"""Parsing helpers shared by normalisers."""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timezone

import pandas as pd

PATHOGEN_ALIASES = {
    "sars-cov-2": "sars-cov-2", "sars cov 2": "sars-cov-2", "covid-19": "sars-cov-2", "covid": "sars-cov-2", "sarscov2": "sars-cov-2",
    "influenza a": "influenza-a", "influenza-a": "influenza-a", "flu a": "influenza-a", "infa": "influenza-a",
    "h5n1": "influenza-a-h5n1", "influenza a(h5n1)": "influenza-a-h5n1", "influenza-a-h5n1": "influenza-a-h5n1",
    "highly pathogenic avian influenza": "influenza-a-h5n1", "hpai": "influenza-a-h5n1", "avian influenza": "influenza-a-h5n1",
    "rsv": "rsv", "respiratory syncytial virus": "rsv", "norovirus": "norovirus", "mpox": "mpox", "monkeypox": "mpox",
    "salmonella": "salmonella-enterica", "salmonella enterica": "salmonella-enterica", "salmonella-enterica": "salmonella-enterica",
    "e. coli": "escherichia-coli", "escherichia coli": "escherichia-coli", "e.coli": "escherichia-coli", "escherichia-coli": "escherichia-coli",
    "klebsiella pneumoniae": "klebsiella-pneumoniae", "k. pneumoniae": "klebsiella-pneumoniae", "klebsiella-pneumoniae": "klebsiella-pneumoniae",
    "cholera": "vibrio-cholerae", "vibrio cholerae": "vibrio-cholerae", "vibrio-cholerae": "vibrio-cholerae",
    "leptospirosis": "leptospira", "leptospira": "leptospira",
}


def is_blank(v) -> bool:
    if v is None:
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    return isinstance(v, str) and v.strip() in ("", "NA", "N/A", "na", "null", "NULL", "None", "nan")


def parse_float(v) -> float | None:
    if is_blank(v):
        return None
    try:
        f = float(str(v).replace(",", "").strip())
    except ValueError:
        return None
    return None if math.isnan(f) or math.isinf(f) else f


def parse_int(v) -> int | None:
    f = parse_float(v)
    return int(round(f)) if f is not None else None


def parse_date(v) -> datetime | None:
    if is_blank(v):
        return None
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day, tzinfo=timezone.utc)
    s = str(v).strip()
    # Socrata floating timestamps: 2024-01-06T00:00:00.000
    try:
        ts = pd.to_datetime(s, utc=True, dayfirst=bool(re.match(r"^\d{2}[/-]\d{2}[/-]\d{4}$", s)))
    except (ValueError, TypeError, OverflowError):
        return None
    if pd.isna(ts):
        return None
    return ts.to_pydatetime()


def map_pathogen(v) -> str | None:
    if is_blank(v):
        return None
    key = str(v).strip().lower()
    return PATHOGEN_ALIASES.get(key, key.replace(" ", "-"))


def clean(v):
    return None if is_blank(v) else (v.strip() if isinstance(v, str) else v)
