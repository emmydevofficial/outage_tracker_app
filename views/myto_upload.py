"""
### FILE: views/myto_upload.py
Super Admin only: upload NERC's MYTO feeder band/tariff order (issued
every ~4 months) and update tcn_sla_compliance's band + per-feeder tariff
accordingly. See myto_import.py for the pure matching/classification
logic this page just wires up to the database and the upload widget.

Nothing is written until the preview below is reviewed and "Apply" is
clicked. Anything the matcher can't resolve confidently (MYTO's own
sub-rows disagreeing, or an ambiguous name match) is never auto-applied --
it's exported in the "Flagged for review" sheet, shaped so it can be
hand-corrected and re-uploaded through Upload Band/Tariff Update instead.
"""
import io
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import myto_import as M
from utils.activity_log import log_activity
from utils.auth import require_super_admin
from utils.branding import one_indexed, page_header
from utils.db import get_engine, insert_sla_feeder, list_sla_feeders_full, update_sla_feeder_band_tariff

page_header("Upload MYTO Tariff Update", "33kV Feeder Network · NERC Multi-Year Tariff Order")
require_super_admin()
st.caption(
    "Upload the NERC MYTO feeder register (issued roughly every 4 months). This reads the band and "
    "Non-MD tariff for every 33kV-and-up feeder, matches it against the SLA compliance table, and shows "
    "you exactly what would change before anything is written. 11kV feeders are never imported."
)

uploaded = st.file_uploader("MYTO workbook (.xlsx)", type=["xlsx"], key="myto_file")
if not uploaded:
    st.stop()

try:
    myto_df = M.parse_myto_workbook(uploaded)
except KeyError:
    st.error("Couldn't find a 'Feeders' sheet in this workbook -- is this the right MYTO file?")
    st.stop()
except Exception as exc:
    st.error(f"Couldn't read this file: {exc}")
    st.stop()

if myto_df.empty:
    st.warning("No in-scope (33kV+, recognized DisCo) feeder rows found in this file.")
    st.stop()

sla_df = list_sla_feeders_full()
result = M.classify_myto_rows(myto_df, sla_df)
frames = result.as_frames()

st.success(f"Parsed {len(myto_df):,} in-scope feeder rows from the upload.")
c1, c2, c3, c4 = st.columns(4)
c1.metric("Will change", len(frames["changed"]))
c2.metric("Already correct", len(frames["unchanged"]))
c3.metric("New feeders", len(frames["new"]))
c4.metric("Flagged for review", len(frames["flagged"]))

tabs = st.tabs(["Will Change", "Already Correct", "New Feeders", "Flagged for Review"])
with tabs[0]:
    st.dataframe(one_indexed(frames["changed"]), use_container_width=True)
with tabs[1]:
    st.dataframe(one_indexed(frames["unchanged"]), use_container_width=True)
with tabs[2]:
    st.dataframe(one_indexed(frames["new"]), use_container_width=True)
with tabs[3]:
    st.dataframe(one_indexed(frames["flagged"]), use_container_width=True)
    if not frames["flagged"].empty:
        st.caption(
            "These need a human decision -- nothing here gets applied. Download the report below, fix the "
            "Band/Tariff by hand in the 'Flagged (for manual fix)' sheet, and re-upload that sheet through "
            "the 'Upload Band/Tariff Update' page."
        )


def _report_bytes() -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        frames["changed"].to_excel(writer, sheet_name="Changed", index=False)
        frames["unchanged"].to_excel(writer, sheet_name="Unchanged", index=False)
        frames["new"].to_excel(writer, sheet_name="New Feeders", index=False)
        flagged_export = frames["flagged"][["region", "disco", "station", "feeder_name", "new_band", "new_tariff", "reason"]].rename(
            columns={"new_band": "Band", "new_tariff": "Tariff", "region": "Region", "disco": "DisCo",
                     "station": "Station", "feeder_name": "Feeder Name", "reason": "Reason"})
        flagged_export.to_excel(writer, sheet_name="Flagged (for manual fix)", index=False)
    return buf.getvalue()


st.download_button(
    "Download full report (.xlsx)", data=_report_bytes(),
    file_name="myto_import_report.xlsx",
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
)

st.divider()
if frames["changed"].empty and frames["new"].empty:
    st.info("Nothing to apply -- every matched feeder is already correct.")
    st.stop()

st.warning(
    f"Applying will update **{len(frames['changed'])}** existing feeder(s) and add "
    f"**{len(frames['new'])}** new feeder(s). Rows in 'Flagged for Review' are never touched."
)
if st.button("Apply These Changes", type="primary"):
    user = st.session_state.get("username")
    for row in frames["changed"].itertuples():
        min_hrs, max_hrs = M.band_hours(row.new_band)
        update_sla_feeder_band_tariff(int(row.sla_id), row.new_band, float(row.new_tariff),
                                       min_hrs, max_hrs, "myto_import", user)
    for row in frames["new"].itertuples():
        min_hrs, max_hrs = M.band_hours(row.new_band)
        insert_sla_feeder(row.region, row.disco, row.station, row.feeder_name, row.new_band,
                           float(row.new_tariff), min_hrs, max_hrs, "myto_import", user)
    list_sla_feeders_full.clear()
    log_activity(
        "myto_import",
        f"Applied MYTO update: {len(frames['changed'])} changed, {len(frames['new'])} new, "
        f"{len(frames['flagged'])} flagged for review",
    )
    st.success(f"Applied: {len(frames['changed'])} updated, {len(frames['new'])} new feeders added.")
    st.balloons()
