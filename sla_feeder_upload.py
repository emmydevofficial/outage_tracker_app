"""Pure functions for the manual Band/Tariff upload (views/feeder_band_tariff_upload.py).

Unlike the MYTO import, this file is already shaped like tcn_sla_compliance
itself (Region, DisCo, Station, Feeder Name, Band, Tariff) -- it's meant to
be a round-trip of the Tariff Settings page's "download all feeders"
export, hand-edited in Excel, and re-uploaded. So matching is a direct
natural-key lookup (DisCo + Feeder Name + Station when given), not fuzzy
extraction -- and it's update-only: a row with no match is reported as
not-found rather than inserted as new (confirmed with the business owner;
only the MYTO import creates new feeders).
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field

import openpyxl
import pandas as pd

from reliability_report.data import normalize_feeder as _normalize_feeder
from reliability_report.data import normalize_station as _normalize_station

VALID_BANDS = {"A", "B", "C", "D", "E"}

_EXPECTED_HEADERS = {
    "region": "region", "disco": "disco", "station": "station",
    "feeder name": "feeder_name", "feeder_name": "feeder_name",
    "band": "band", "tariff": "tariff", "tariff (ngn/kwh)": "tariff",
    "tariff (₦/kwh)": "tariff", "non-md tariff (₦/kwh)": "tariff",
}


def _read_rows(file) -> list[dict]:
    """file: a path, bytes, or file-like object. Accepts .xlsx or .csv,
    matched by the uploaded filename when available."""
    name = getattr(file, "name", "") or ""
    if isinstance(file, (bytes, bytearray)):
        file = io.BytesIO(file)

    if name.lower().endswith(".csv"):
        df = pd.read_csv(file, dtype=str)
    else:
        wb = openpyxl.load_workbook(file, data_only=True, read_only=True)
        ws = wb.worksheets[0]
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        header, body = rows[0], rows[1:]
        df = pd.DataFrame(body, columns=header)

    df.columns = [_EXPECTED_HEADERS.get(str(c).strip().lower(), str(c).strip().lower()) for c in df.columns]
    return df.to_dict("records")


def parse_upload(file) -> pd.DataFrame:
    """Returns one row per parseable upload row: disco, station, feeder_name,
    band, tariff, plus the original row index for error reporting. Rows
    missing a disco/feeder name/valid band/parseable tariff are dropped
    with a reason, returned separately."""
    records = _read_rows(file)
    rows, errors = [], []
    for i, rec in enumerate(records, start=2):  # +1 header, +1 to be 1-indexed for the user
        disco = str(rec.get("disco") or "").strip().upper()
        feeder_name = str(rec.get("feeder_name") or "").strip()
        station = str(rec.get("station") or "").strip() or None
        region = str(rec.get("region") or "").strip() or None
        band = str(rec.get("band") or "").strip().upper()
        tariff_raw = rec.get("tariff")

        if not disco or not feeder_name:
            errors.append({"row": i, "reason": "Missing DisCo or Feeder Name"})
            continue
        if band not in VALID_BANDS:
            errors.append({"row": i, "reason": f"Invalid band {band!r} (must be A-E)"})
            continue
        try:
            tariff = round(float(tariff_raw), 2)
        except (TypeError, ValueError):
            errors.append({"row": i, "reason": f"Invalid tariff {tariff_raw!r}"})
            continue

        rows.append({
            "region": region, "disco": disco, "station": station, "feeder_name": feeder_name,
            "feeder_norm": _normalize_feeder(feeder_name), "station_norm": _normalize_station(station) if station else None,
            "band": band, "tariff": tariff,
        })
    return pd.DataFrame(rows), pd.DataFrame(errors)


@dataclass
class UploadResult:
    updated: list = field(default_factory=list)
    unchanged: list = field(default_factory=list)
    flagged: list = field(default_factory=list)
    not_found: list = field(default_factory=list)

    def as_frames(self) -> dict[str, pd.DataFrame]:
        cols = ["region", "disco", "station", "feeder_name", "old_band", "new_band",
                "old_tariff", "new_tariff", "reason", "sla_id"]
        return {
            name: pd.DataFrame(rows, columns=cols) if rows else pd.DataFrame(columns=cols)
            for name, rows in (
                ("updated", self.updated), ("unchanged", self.unchanged),
                ("flagged", self.flagged), ("not_found", self.not_found),
            )
        }


def match_and_classify(upload_df: pd.DataFrame, sla_df: pd.DataFrame) -> UploadResult:
    """sla_df: tcn_sla_compliance's current rows (id, region, disco, station,
    feeder_name, feeder_band, feeder_tariff_ngn_per_kwh)."""
    result = UploadResult()
    if upload_df.empty:
        return result

    sla_df = sla_df.copy()
    sla_df["feeder_norm"] = sla_df["feeder_name"].map(_normalize_feeder)
    sla_df["station_norm"] = sla_df["station"].map(_normalize_station)
    sla_df["disco_norm"] = sla_df["disco"].astype(str).str.strip().str.upper()

    # exact key: (disco, station, feeder) when the upload gave a station
    exact_lookup: dict[tuple, list[dict]] = {}
    # loose key: (disco, feeder) only, used when the upload left station blank
    loose_lookup: dict[tuple, list[dict]] = {}
    for r in sla_df.itertuples():
        rec = r._asdict()
        exact_lookup.setdefault((rec["disco_norm"], rec["station_norm"], rec["feeder_norm"]), []).append(rec)
        loose_lookup.setdefault((rec["disco_norm"], rec["feeder_norm"]), []).append(rec)

    for row in upload_df.itertuples():
        row = row._asdict()
        if row["station_norm"]:
            candidates = exact_lookup.get((row["disco"], row["station_norm"], row["feeder_norm"]), [])
        else:
            candidates = loose_lookup.get((row["disco"], row["feeder_norm"]), [])

        if len(candidates) > 1:
            result.flagged.append((
                row["region"], row["disco"], row["station"], row["feeder_name"], None, row["band"],
                None, row["tariff"], f"{len(candidates)} existing rows match -- add Station to disambiguate", None,
            ))
            continue

        if not candidates:
            result.not_found.append((
                row["region"], row["disco"], row["station"], row["feeder_name"], None, row["band"],
                None, row["tariff"], "No matching feeder in the database -- not updated", None,
            ))
            continue

        sla_row = candidates[0]
        old_band = (sla_row.get("feeder_band") or "").strip().upper() or None
        old_tariff = sla_row.get("feeder_tariff_ngn_per_kwh")
        old_tariff = round(float(old_tariff), 2) if old_tariff is not None else None

        if old_band == row["band"] and old_tariff == row["tariff"]:
            result.unchanged.append((
                sla_row.get("region"), sla_row.get("disco"), sla_row.get("station"), sla_row.get("feeder_name"),
                old_band, row["band"], old_tariff, row["tariff"], "Already matches upload", sla_row.get("id"),
            ))
        else:
            result.updated.append((
                sla_row.get("region"), sla_row.get("disco"), sla_row.get("station"), sla_row.get("feeder_name"),
                old_band, row["band"], old_tariff, row["tariff"], "Updated from upload", sla_row.get("id"),
            ))

    return result
