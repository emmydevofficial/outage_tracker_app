"""Pure functions for the MYTO (NERC Multi-Year Tariff Order) feeder
band/tariff import: parsing the uploaded workbook, matching its rows
against tcn_sla_compliance, and classifying each match. No Streamlit, no
database -- views/myto_upload.py wires this up to the DB and the upload
widget; this module is unit-testable on its own.

Matching strategy (confirmed with the business owner before building):
  - Only 33kV-and-up feeders are in scope; 11kV rows are dropped entirely.
  - Matching is scoped per-DisCo first, via a fixed 11-entry mapping from
    the MYTO file's corporate DisCo abbreviations (AEDC, IBEDC, ...) to
    this app's own city-style disco names (ABUJA, IBADAN, ...).
  - Some DisCos (AEDC, EKEDP, IE) write composite names that embed the
    station + the actual feeder code in one string, e.g.
    "132KV APO TS_33KV FDR H1_G22_1LEFT" -- the real match key is the
    embedded "33KV FDR H1" token, not the whole string. Other DisCos'
    names are already close to one-row-per-feeder and are matched as-is.
  - MYTO's own band is authoritative over whatever's currently in
    tcn_sla_compliance -- but if several MYTO rows collapse onto the same
    DB feeder and they disagree with each other (different bands, or
    different tariffs), that's flagged for manual review rather than
    auto-resolved either way, same as a match the system can't make
    confidently at all.
  - A MYTO row/group with no match in tcn_sla_compliance at all becomes a
    new feeder (inserted), unless its own sub-rows disagree with each
    other -- that's flagged too, since there'd be no way to know which
    value to insert.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

import openpyxl
import pandas as pd

from reliability_report.data import normalize_feeder as _base_normalize_feeder

# MYTO's corporate DisCo abbreviations -> this app's own city-style disco
# names (confirmed against tcn_sla_compliance's actual DISTINCT disco
# values). EKEDP is MYTO's own consistent spelling, confirmed across two
# independent NERC-sourced files -- not a typo.
DISCO_TO_DB = {
    "AEDC": "ABUJA",
    "BEDC": "BENIN",
    "EEDC": "ENUGU",
    "EKEDP": "EKO",
    "IBEDC": "IBADAN",
    "IE": "IKEJA",
    "JED": "JOS",
    "KAEDC": "KADUNA",
    "KEDCO": "KANO",
    "PHED": "PORT HARCOURT",
    "YEDC": "YOLA",
}

# Band -> minimum supply hours/day, confirmed against both the MYTO
# "Band Tariffs" sheet and the live tcn_sla_compliance data. Two legacy
# report pages (generate_reports.py, reliability_kpi_report.py) read
# maximum_outage_hours directly rather than deriving it from feeder_band,
# so both columns must be rewritten together whenever a band changes --
# never write feeder_band alone.
BAND_MIN_SUPPLY_HOURS = {"A": 20, "B": 16, "C": 12, "D": 8, "E": 4}


def band_hours(band: str) -> tuple[int, int]:
    """(minimum_supply_hours, maximum_outage_hours) for a band letter."""
    min_supply = BAND_MIN_SUPPLY_HOURS[band]
    return min_supply, 24 - min_supply


FEEDERS_HEADER_ROW = 4  # 1-indexed: rows 1-3 are title/subtitle/blank in the known MYTO template
FEEDERS_COLUMNS = [
    "disco", "sn", "feeder_name", "band", "min_supply_hrs",
    "non_md_tariff", "md1_tariff", "md2_tariff", "location", "streets", "note",
]

_11KV_RE = re.compile(r"\b11\s*-?\s*KV\b")


def is_11kv(feeder_name: str) -> bool:
    n = (feeder_name or "").upper()
    return bool(_11KV_RE.search(n)) or n.startswith("11-")


def normalize_myto_name(name: str) -> str:
    """Same alphanumeric-only normalization used elsewhere in the app
    (strips 33KV/FDR/FEEDER, fixes 0/O), plus MYTO-specific tokens that
    don't appear in the app's own feeder names."""
    s = (name or "").upper()
    s = re.sub(r"\b(132\s*KV|330\s*KV|INCOMER)\b", "", s)
    return _base_normalize_feeder(s)


_FDR_SEGMENT_RE = re.compile(r"FDR", re.IGNORECASE)


def extract_feeder_token(raw_name: str) -> str:
    """For a composite name like "132KV APO TS_33KV FDR H1_G22_1LEFT",
    returns the embedded feeder-code segment ("33KV FDR H1") rather than
    the whole string, since that's the part that actually matches this
    app's own feeder_name convention. Falls back to the last underscore
    segment, then the whole name, for composite styles with no literal
    "FDR" token (e.g. EKEDP's "AGBARA TS_AGBARA LOCAL T6")."""
    if "_" not in raw_name:
        return raw_name
    segments = raw_name.split("_")
    for seg in segments:
        if _FDR_SEGMENT_RE.search(seg):
            return seg
    return segments[-1]


def parse_myto_workbook(file) -> pd.DataFrame:
    """file: a path, bytes, or file-like object (e.g. Streamlit's
    UploadedFile). Returns one row per in-scope (33kV+, mapped disco,
    non-blank feeder name) MYTO feeder, already DisCo-mapped."""
    if isinstance(file, (bytes, bytearray)):
        file = io.BytesIO(file)
    wb = openpyxl.load_workbook(file, data_only=True, read_only=True)
    ws = wb["Feeders"]

    rows = []
    for row in ws.iter_rows(min_row=FEEDERS_HEADER_ROW + 1, values_only=True):
        rec = dict(zip(FEEDERS_COLUMNS, row))
        disco_raw = (rec.get("disco") or "").strip() if isinstance(rec.get("disco"), str) else rec.get("disco")
        feeder_name = rec.get("feeder_name")
        if not disco_raw or not isinstance(feeder_name, str) or not feeder_name.strip():
            continue  # stray/summary rows, or rows with no disco mapping at all
        db_disco = DISCO_TO_DB.get(str(disco_raw).strip().upper())
        if db_disco is None:
            continue  # unrecognized disco code -- shouldn't happen with a real MYTO file, but never guess
        feeder_name = feeder_name.strip()
        if is_11kv(feeder_name):
            continue
        band = str(rec.get("band") or "").strip().upper()
        if band not in ("A", "B", "C", "D", "E"):
            continue  # e.g. the "843/845" stray-count artifact seen in a real file
        try:
            tariff = round(float(rec.get("non_md_tariff")), 2)
        except (TypeError, ValueError):
            continue
        rows.append({
            "disco_raw": disco_raw,
            "disco": db_disco,
            "feeder_name_raw": feeder_name,
            "match_token": normalize_myto_name(extract_feeder_token(feeder_name)),
            "band": band,
            "tariff": tariff,
            "location": rec.get("location"),
        })
    return pd.DataFrame(rows)


@dataclass
class ClassificationResult:
    changed: list = field(default_factory=list)
    unchanged: list = field(default_factory=list)
    flagged: list = field(default_factory=list)
    new: list = field(default_factory=list)

    def as_frames(self) -> dict[str, pd.DataFrame]:
        cols = ["region", "disco", "station", "feeder_name", "old_band", "new_band",
                "old_tariff", "new_tariff", "reason", "sla_id"]
        return {
            name: pd.DataFrame(rows, columns=cols) if rows else pd.DataFrame(columns=cols)
            for name, rows in (
                ("changed", self.changed), ("unchanged", self.unchanged),
                ("flagged", self.flagged), ("new", self.new),
            )
        }


def classify_myto_rows(myto_df: pd.DataFrame, sla_df: pd.DataFrame) -> ClassificationResult:
    """sla_df: tcn_sla_compliance's current rows -- must include id, region,
    disco, station, feeder_name, feeder_band, feeder_tariff_ngn_per_kwh."""
    result = ClassificationResult()
    if myto_df.empty:
        return result

    sla_lookup: dict[tuple[str, str], list[dict]] = {}
    for r in sla_df.itertuples():
        key = (r.disco, normalize_myto_name(r.feeder_name))
        sla_lookup.setdefault(key, []).append(r._asdict() if hasattr(r, "_asdict") else dict(zip(sla_df.columns, r)))

    for (disco, token), grp in myto_df.groupby(["disco", "match_token"]):
        distinct = grp[["band", "tariff"]].drop_duplicates()
        candidates = sla_lookup.get((disco, token), [])

        if len(distinct) > 1:
            # MYTO's own sub-rows disagree with each other for this feeder --
            # never auto-pick, regardless of whether a DB match exists.
            pairs = ", ".join(f"{b}/₦{t}" for b, t in distinct.values)
            sla_row = candidates[0] if candidates else None
            result.flagged.append((
                sla_row.get("region") if sla_row else None, disco,
                sla_row.get("station") if sla_row else None,
                grp["feeder_name_raw"].iloc[0], sla_row.get("feeder_band") if sla_row else None, None,
                sla_row.get("feeder_tariff_ngn_per_kwh") if sla_row else None, None,
                f"MYTO itself disagrees across sub-rows: {pairs}", sla_row.get("id") if sla_row else None,
            ))
            continue

        new_band, new_tariff = distinct.iloc[0]["band"], distinct.iloc[0]["tariff"]

        if len(candidates) > 1:
            result.flagged.append((
                None, disco, None, grp["feeder_name_raw"].iloc[0], None, new_band, None, new_tariff,
                f"{len(candidates)} existing SLA rows match this name ambiguously", None,
            ))
            continue

        if not candidates:
            result.new.append((
                None, disco, None, grp["feeder_name_raw"].iloc[0], None, new_band, None, new_tariff,
                "No existing SLA row matched -- new feeder", None,
            ))
            continue

        sla_row = candidates[0]
        old_band = (sla_row.get("feeder_band") or "").strip().upper() or None
        old_tariff = sla_row.get("feeder_tariff_ngn_per_kwh")
        old_tariff = round(float(old_tariff), 2) if old_tariff is not None else None

        if old_band == new_band and old_tariff == new_tariff:
            result.unchanged.append((
                sla_row.get("region"), disco, sla_row.get("station"), sla_row.get("feeder_name"),
                old_band, new_band, old_tariff, new_tariff, "Already matches MYTO", sla_row.get("id"),
            ))
        else:
            result.changed.append((
                sla_row.get("region"), disco, sla_row.get("station"), sla_row.get("feeder_name"),
                old_band, new_band, old_tariff, new_tariff, "MYTO overrides current value", sla_row.get("id"),
            ))

    return result
