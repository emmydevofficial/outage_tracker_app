"""
### FILE: views/myto_pdf_extract.py
Super Admin only: upload NERC's monthly per-DisCo "Supplementary Order"
PDFs and let Claude read the tariff table + feeder roster out of each one,
producing a workbook shaped exactly like the official MYTO template. This
page never writes to the database -- download the generated workbook and
upload it through the existing "Upload MYTO" page to actually apply
anything. See myto_pdf_extract.py for the extraction logic.
"""
import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import myto_pdf_extract as X
from utils.auth import require_super_admin
from utils.branding import one_indexed, page_header

page_header("Extract MYTO from PDFs", "33kV Feeder Network · AI-Assisted Extraction")
require_super_admin()
st.caption(
    "Upload NERC's monthly per-DisCo Supplementary Order PDFs. Claude reads each one's approved tariff "
    "table and feeder roster, and this page builds a workbook in the same shape as the official MYTO "
    "file. Nothing is written to the database here -- download the result below, then upload it on the "
    "'Upload MYTO' page like any other MYTO file."
)

ai_provider = os.getenv("AI_PROVIDER")
ai_api_key = os.getenv("AI_API_KEY")
ai_model = os.getenv("AI_MODEL")

if ai_provider != "anthropic" or not ai_api_key:
    st.error(
        "This page needs AI_PROVIDER=anthropic and AI_API_KEY set in .env (same settings Monthly Load "
        "Review uses). Ask an admin to configure these before using PDF extraction."
    )
    st.stop()

uploaded_files = st.file_uploader(
    "DisCo Supplementary Order PDFs", type=["pdf"], accept_multiple_files=True, key="myto_pdf_files"
)
if not uploaded_files:
    st.stop()

if st.button("Extract", type="primary"):
    extractions = []
    progress = st.progress(0.0)
    for i, f in enumerate(uploaded_files):
        with st.spinner(f"Reading {f.name}..."):
            try:
                result = X.extract_myto_rows_from_pdf(f.getvalue(), f.name, ai_api_key, ai_model)
            except Exception as exc:
                result = {"disco_code": None, "rows": [], "notes": "", "warnings": [f"Failed: {exc}"], "usage": {}}
            result["filename"] = f.name
            extractions.append(result)
        progress.progress((i + 1) / len(uploaded_files))
    st.session_state["_myto_pdf_extractions"] = extractions

extractions = st.session_state.get("_myto_pdf_extractions")
if not extractions:
    st.stop()

total_rows = sum(len(e["rows"]) for e in extractions)
total_in = sum(e.get("usage", {}).get("input_tokens", 0) for e in extractions)
total_out = sum(e.get("usage", {}).get("output_tokens", 0) for e in extractions)

st.success(f"Extracted {total_rows:,} feeder rows from {len(extractions)} file(s).")
st.caption(f"Token usage this run: {total_in:,} input / {total_out:,} output (across all files).")

for ext in extractions:
    with st.expander(f"{ext['filename']} — {ext.get('disco_code') or 'unrecognized DisCo'} — {len(ext['rows'])} feeders"):
        if ext.get("notes"):
            st.info(ext["notes"])
        for w in ext.get("warnings", []):
            st.warning(w)
        if ext["rows"]:
            st.dataframe(one_indexed(pd.DataFrame(ext["rows"])), use_container_width=True)

if total_rows == 0:
    st.warning("No usable rows extracted -- check the warnings above before downloading.")
    st.stop()

workbook_bytes = X.build_myto_workbook(extractions)

c1, c2 = st.columns(2)
with c1:
    st.download_button(
        "Download MYTO-shaped workbook (.xlsx)",
        data=workbook_bytes,
        file_name="myto_ai_extracted.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
with c2:
    if st.button("Continue to Upload MYTO →", type="primary"):
        st.session_state["_myto_ai_workbook_bytes"] = workbook_bytes
        st.switch_page("views/myto_upload.py")
st.caption("Either download it to review by hand first, or continue straight to the matching/preview step.")
