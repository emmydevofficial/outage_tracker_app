"""Pure-ish functions for extracting MYTO feeder band/tariff data directly
from NERC's monthly per-DisCo "Supplementary Order" PDFs via Claude's
document understanding -- an alternative front door to the existing MYTO
Excel upload (views/myto_upload.py). This module never touches that page
or myto_import.py's matching/classification logic: its only job is to
produce a workbook in the exact shape parse_myto_workbook() already
expects (see myto_import.FEEDERS_COLUMNS / FEEDERS_HEADER_ROW), so the
existing upload flow can consume it completely unmodified.

Confirmed against 11 real sample PDFs (one per DisCo, Sept 2026): each
file is a monthly NERC order containing, among much legal/financial
narrative that is not needed here, (1) a short per-band "Approved Allowed
Tariffs" table (Non-MD rate per band A-E), and (2) a feeder roster
appendix listing every feeder's current Band. Tariff is set per
DisCo+Band, not independently per feeder -- every feeder in the same
DisCo+Band shares one rate, which matches this app's existing
disco+band matching design (myto_import.DISCO_TO_DB).
"""
from __future__ import annotations

import base64
import io
import re

import openpyxl

from myto_import import DISCO_TO_DB, is_11kv

FILENAME_DISCO_RE = re.compile(r"^([A-Z]+)_HOLDCO", re.IGNORECASE)

EXTRACTION_SYSTEM_PROMPT = """You are reading a NERC (Nigerian Electricity Regulatory Commission) monthly Supplementary Order PDF for one electricity distribution company (DisCo). Extract two things with care, since this data feeds billing-relevant calculations:

1. The "Approved Allowed Tariffs" table (sometimes titled "Table 3" or similar) listing Naira-per-kWh rates by tariff class for bands A through E. Use the NON-MD rate for each band (e.g. "A - Non-MD", "B - Non-MD"). If the table has multiple date/period columns, use the most recent one, or the one explicitly marked as currently effective.
2. The feeder roster appendix that lists EVERY feeder under this DisCo's service level commitments, with its current Band (A-E). This is usually the largest table in the document, titled something like "Service Level Commitments" -- not the shorter "downgrade" or "compensation" lists, which only cover a handful of feeders flagged that month. Extract every row from the full roster, using the feeder name exactly as written. Skip any feeder whose name contains "11KV" or "11-KV" -- this app only tracks 33kV and above.

If you cannot confidently find either table, say so in the notes field rather than guessing at values."""

EXTRACTION_TOOL = {
    "name": "submit_myto_extraction",
    "description": "Submit the extracted tariff table and feeder roster from this NERC order PDF.",
    "input_schema": {
        "type": "object",
        "properties": {
            "disco_code": {
                "type": "string",
                "description": "The DisCo's corporate abbreviation as written in the document, e.g. AEDC, EKEDP, IBEDC.",
            },
            "tariff_table": {
                "type": "object",
                "description": "Non-MD tariff rate (Naira/kWh) per band letter.",
                "properties": {
                    "A": {"type": "number"}, "B": {"type": "number"}, "C": {"type": "number"},
                    "D": {"type": "number"}, "E": {"type": "number"},
                },
            },
            "feeders": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "feeder_name": {"type": "string"},
                        "band": {"type": "string", "enum": ["A", "B", "C", "D", "E"]},
                    },
                    "required": ["feeder_name", "band"],
                },
            },
            "notes": {"type": "string", "description": "Any caveats, ambiguity, or tables you could not find."},
        },
        "required": ["disco_code", "tariff_table", "feeders"],
    },
}


def infer_disco_from_filename(filename: str) -> str | None:
    m = FILENAME_DISCO_RE.match(filename or "")
    if not m:
        return None
    code = m.group(1).upper()
    return code if code in DISCO_TO_DB else None


def extract_myto_rows_from_pdf(pdf_bytes: bytes, filename: str, api_key: str, model: str) -> dict:
    """Calls Claude once against the whole PDF. Returns:
    {disco_code, rows: [{feeder_name, band, tariff}], notes, warnings, usage}.
    rows already excludes 11kV feeders and skips any feeder whose band has
    no matching tariff_table entry (flagged in warnings instead of guessed).
    """
    import anthropic

    client = anthropic.Anthropic(api_key=api_key)
    b64 = base64.b64encode(pdf_bytes).decode("ascii")
    msg = client.messages.create(
        model=model,
        max_tokens=16000,
        system=EXTRACTION_SYSTEM_PROMPT,
        tools=[EXTRACTION_TOOL],
        tool_choice={"type": "tool", "name": "submit_myto_extraction"},
        messages=[{
            "role": "user",
            "content": [
                {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": b64}},
                {"type": "text", "text": f"Extract the tariff table and feeder roster from this file ({filename})."},
            ],
        }],
    )
    result = next(b.input for b in msg.content if b.type == "tool_use")

    filename_disco = infer_disco_from_filename(filename)
    doc_disco = (result.get("disco_code") or "").strip().upper() or None
    warnings: list[str] = []
    if filename_disco and doc_disco and filename_disco != doc_disco:
        warnings.append(
            f"Filename suggests {filename_disco} but the document itself says {doc_disco} -- used {filename_disco}."
        )
    disco_code = filename_disco or doc_disco

    tariff_table = {str(k).strip().upper(): v for k, v in (result.get("tariff_table") or {}).items()}

    rows = []
    for f in result.get("feeders", []):
        name = (f.get("feeder_name") or "").strip()
        band = (f.get("band") or "").strip().upper()
        if not name or band not in ("A", "B", "C", "D", "E"):
            continue
        if is_11kv(name):
            continue
        tariff = tariff_table.get(band)
        if tariff is None:
            warnings.append(f"No tariff found for band {band} ({name}) -- skipped.")
            continue
        try:
            tariff = round(float(tariff), 2)
        except (TypeError, ValueError):
            warnings.append(f"Non-numeric tariff for band {band} ({name}) -- skipped.")
            continue
        rows.append({"feeder_name": name, "band": band, "tariff": tariff})

    if not disco_code:
        warnings.append("Could not determine this file's DisCo code -- all its rows were dropped.")
        rows = []

    return {
        "disco_code": disco_code,
        "rows": rows,
        "notes": result.get("notes") or "",
        "warnings": warnings,
        "usage": {"input_tokens": msg.usage.input_tokens, "output_tokens": msg.usage.output_tokens},
    }


def build_myto_workbook(extractions: list[dict]) -> bytes:
    """extractions: a list of extract_myto_rows_from_pdf() results (one per
    uploaded PDF). Writes a workbook shaped exactly like the real MYTO
    template (myto_import.FEEDERS_COLUMNS / FEEDERS_HEADER_ROW: 3 header
    rows, column headers on row 4, data from row 5), so it can be uploaded
    directly into the existing "Upload MYTO" page with no changes there.
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Feeders"
    ws.append(["AI-extracted from NERC Supplementary Order PDFs"])
    ws.append([])
    ws.append([])
    ws.append(["DisCo", "S/N", "Feeder Name", "Band", "Min Supply Hrs",
               "Non-MD Tariff", "MD1 Tariff", "MD2 Tariff", "Location", "Streets", "Note"])
    sn = 1
    for ext in extractions:
        disco = ext.get("disco_code") or "UNKNOWN"
        for row in ext.get("rows", []):
            ws.append([disco, sn, row["feeder_name"], row["band"], None,
                       row["tariff"], None, None, None, None, None])
            sn += 1
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
