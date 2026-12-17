"""
### FILE: views/feeder_band_tariff_upload.py
Super Admin only: upload a CSV/Excel file shaped like the SLA compliance
table itself (Region, DisCo, Station, Feeder Name, Band, Tariff) to
directly correct a feeder's band and tariff. Update-only -- a row with no
match in the database is reported, never inserted as a new feeder (only
Upload MYTO does that). See sla_feeder_upload.py for the matching logic.

This is the round-trip partner of Tariff Settings' "Download All Feeders"
button, and of Upload MYTO's "Flagged for Review" sheet -- download,
hand-correct Band/Tariff in Excel, re-upload here.
"""
import datetime as dt
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import myto_import as M
import sla_feeder_upload as S
from utils.activity_log import log_activity
from utils.auth import require_super_admin
from utils.branding import one_indexed, page_header
from utils.db import list_sla_feeders_full, record_tariff_history_batch, update_sla_feeder_band_tariff

page_header("Upload Band/Tariff Update", "33kV Feeder Network · Direct SLA Correction")
require_super_admin()
st.caption(
    "Upload a CSV or Excel file with columns Region, DisCo, Station, Feeder Name, Band, Tariff -- the same "
    "shape as the 'Download All Feeders' button on Tariff Settings. Only Band and Tariff are ever changed; "
    "a row that doesn't match an existing feeder is reported, not created (use Upload MYTO for new feeders)."
)

uploaded = st.file_uploader("Band/Tariff update file (.csv or .xlsx)", type=["csv", "xlsx"], key="sla_bulk_file")
if not uploaded:
    st.stop()

try:
    upload_df, parse_errors = S.parse_upload(uploaded)
except Exception as exc:
    st.error(f"Couldn't read this file: {exc}")
    st.stop()

if not parse_errors.empty:
    st.warning(f"{len(parse_errors)} row(s) couldn't be read and were skipped:")
    st.dataframe(one_indexed(parse_errors), use_container_width=True)

if upload_df.empty:
    st.warning("No valid rows found in this file.")
    st.stop()

sla_df = list_sla_feeders_full()
result = S.match_and_classify(upload_df, sla_df)
frames = result.as_frames()

st.success(f"Parsed {len(upload_df):,} valid row(s) from the upload.")
c1, c2, c3, c4 = st.columns(4)
c1.metric("Will update", len(frames["updated"]))
c2.metric("Already correct", len(frames["unchanged"]))
c3.metric("Ambiguous", len(frames["flagged"]))
c4.metric("Not found", len(frames["not_found"]))

tabs = st.tabs(["Will Update", "Already Correct", "Ambiguous", "Not Found"])
with tabs[0]:
    st.dataframe(one_indexed(frames["updated"]), use_container_width=True)
with tabs[1]:
    st.dataframe(one_indexed(frames["unchanged"]), use_container_width=True)
with tabs[2]:
    st.dataframe(one_indexed(frames["flagged"]), use_container_width=True)
    if not frames["flagged"].empty:
        st.caption("More than one existing feeder matches this DisCo + Feeder Name. Add a Station value to disambiguate and re-upload.")
with tabs[3]:
    st.dataframe(one_indexed(frames["not_found"]), use_container_width=True)
    if not frames["not_found"].empty:
        st.caption("No existing feeder matched. If this is a genuinely new feeder, add it through Upload MYTO instead.")

st.divider()
if frames["updated"].empty:
    st.info("Nothing to apply -- no row results in a change.")
    st.stop()

st.warning(f"Applying will update **{len(frames['updated'])}** existing feeder(s).")
effective_from = st.date_input(
    "Effective from",
    value=dt.date.today(),
    help="The date these corrected rates actually take effect -- usually today.",
)
if st.button("Apply These Updates", type="primary"):
    user = st.session_state.get("username")
    history_entries = []
    for row in frames["updated"].itertuples():
        min_hrs, max_hrs = M.band_hours(row.new_band)
        update_sla_feeder_band_tariff(int(row.sla_id), row.new_band, float(row.new_tariff),
                                       min_hrs, max_hrs, "manual_upload", user)
        history_entries.append({"sla_id": int(row.sla_id), "region": row.region, "disco": row.disco,
                                 "station": row.station, "feeder_name": row.feeder_name,
                                 "band": row.new_band, "tariff": float(row.new_tariff)})
    record_tariff_history_batch(history_entries, effective_from, "manual_upload", user)
    list_sla_feeders_full.clear()
    log_activity("sla_feeder_bulk_update", f"Applied manual band/tariff update: {len(frames['updated'])} feeder(s), effective {effective_from}")
    st.success(f"Updated {len(frames['updated'])} feeder(s).")
    st.balloons()
