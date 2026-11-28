"""Oversight/history view of every OF.1 Protection Guarantee request,
across every stage and status -- for TCN operators (incl. 'super') and
NISO operators who need to find a request without scrolling a dropdown
of (potentially hundreds of) pending items.

Read-only: no approve/reject/edit here -- that stays on the TCN Review
Queue / NISO Final Approval pages. The magic link column is only shown
to TCN operators (regular or super) or admins, since only TCN manages
links -- NISO has no business resending someone else's fill-link.
"""
import os

import streamlit as st

import db
from auth import current_region, is_admin, is_tcn_operator, pg_sees_all_regions, require_pg_oversight
from branding import one_indexed, page_header
from protection_guarantee import PERMIT_TYPES, format_minutes_as_hours

APP_BASE_URL = os.getenv("INCIDENT_APP_BASE_URL", "http://93.127.137.148:8503")

STATUS_LABELS = {
    "awaiting_technical": "Awaiting Technical Staff",
    "pending_tcn_review": "Pending TCN Review",
    "pending_niso_review": "Pending NISO Review",
    "approved": "Approved",
    "expired": "Expired",
}
STATUS_CHOICES = ["All"] + list(STATUS_LABELS.values())
_LABEL_TO_STATUS = {v: k for k, v in STATUS_LABELS.items()}

page_header("All Protection Guarantee Requests", "OF.1 · Every request, every stage — search, filter, review")
require_pg_oversight()

db.expire_overdue_links()

fc1, fc2, fc3 = st.columns([1.2, 2, 1.3])
status_choice = fc1.selectbox("Status", STATUS_CHOICES, key="all_pg_status_filter")
date_range = fc2.date_input(
    "Created between (optional)", value=(), key="all_pg_date_filter",
    help="Filters by the date the TCN operator created the link -- the one date every request has, regardless of stage.")
search = fc3.text_input("Search file no. / station / staff", key="all_pg_search")

status_filter = _LABEL_TO_STATUS.get(status_choice)
created_from = created_to = None
if isinstance(date_range, (list, tuple)) and len(date_range) == 2:
    created_from, created_to = date_range

region_filter = None if pg_sees_all_regions() else current_region()

df = db.list_protection_guarantee(
    status=status_filter, region=region_filter, created_from=created_from, created_to=created_to)

if search:
    mask = (
        df["file_number"].fillna("").str.contains(search, case=False)
        | df["station_name"].fillna("").str.contains(search, case=False)
        | df["technical_username"].fillna("").str.contains(search, case=False)
    )
    df = df[mask].reset_index(drop=True)

if df.empty:
    st.info("No requests match this filter.")
    st.stop()

show_link = is_admin() or is_tcn_operator()

display = df[["file_number", "status", "region", "technical_username", "station_name", "created_at"]].copy()
display["status"] = display["status"].map(STATUS_LABELS).fillna(display["status"])
display = display.rename(columns={
    "file_number": "File No.", "status": "Status", "region": "Region",
    "technical_username": "Technical Staff", "station_name": "Station", "created_at": "Created",
})
col_config = {}
if show_link:
    display["link"] = df["link_token"].apply(lambda t: f"{APP_BASE_URL}/fill-permit?pg_token={t}" if t else None)
    col_config["link"] = st.column_config.LinkColumn("Fill Link", display_text="Open")

event = st.dataframe(
    one_indexed(display), use_container_width=True, column_config=col_config,
    on_select="rerun", selection_mode="single-row", key="all_pg_table",
)
selected_rows = event.selection.rows if event and event.selection else []
if not selected_rows:
    st.info(f"{len(df)} request(s) — click a row above to see its full details.")
    st.stop()

req = df.iloc[selected_rows[0]].to_dict()

st.divider()
st.subheader(f"{req.get('file_number') or '(no file number yet)'} — "
             f"{PERMIT_TYPES.get(req.get('permit_type'), req.get('permit_type') or '—')} — "
             f"{STATUS_LABELS.get(req['status'], req['status'])}")

if req.get("tcn_rejection_note"):
    st.warning(f"Sent back by TCN: {req['tcn_rejection_note']}")
if req.get("niso_rejection_note"):
    st.warning(f"Sent back by NISO: {req['niso_rejection_note']}")

with st.expander("Stage 1 — Technical Staff", expanded=True):
    st.write(f"**Station:** {req.get('station_name') or '—'}")
    if req.get("issued_date"):
        st.write(f"**Issued at:** {req.get('issued_day')} {req.get('issued_date')}, {req.get('issued_at_time') or '—'}")
        st.write(f"**Surrendered at:** {req.get('surrendered_date') or req.get('issued_date')}, "
                 f"{req.get('surrendered_at_time') or '—'}")
    else:
        st.write("Not filled yet.")
    st.write(f"**Issued to:** {req.get('issued_to_name') or '—'} — {req.get('issued_to_title') or '—'}, "
             f"{req.get('issued_to_department') or '—'}")
    st.write(f"**Description of Work:** {req.get('description_of_work') or '—'}")
    st.write(f"**Additional Apparatus:** {req.get('additional_apparatus') or '—'}")
    st.write(f"**Applicant:** {req.get('applicant_signature_name') or '—'} ({req.get('applicant_signature_date') or '—'})")

with st.expander("Stage 2 — TCN Operator", expanded=req["status"] in ("pending_niso_review", "approved")):
    if req.get("received_by"):
        st.write(f"**Received by:** {req.get('received_by')} ({req.get('received_date')})")
        st.write(f"**Notes Re: Outage:** {req.get('notes_re_outage') or '—'}")
        st.write(f"**Switching Time:** {req.get('switching_time_minutes')} min")
        wt = req.get("working_time_minutes")
        st.write(f"**Working Time:** {format_minutes_as_hours(wt) if wt is not None else '—'}")
        outage_from, outage_to = req.get("apparatus_outage_from"), req.get("apparatus_outage_to")
        st.write(f"**Apparatus Outage:** "
                 f"{outage_from:%Y-%m-%d %H:%M} to {outage_to:%Y-%m-%d %H:%M}" if outage_from and outage_to else "—")
        st.write(f"**Approved by (TCN):** {req.get('tcn_approved_by') or '—'} — "
                 f"{req.get('tcn_approved_time') or '—'} on {req.get('tcn_approved_date') or '—'}")
    else:
        st.write("Not reached yet.")

with st.expander("Stage 3 — NISO Final Approval", expanded=req["status"] == "approved"):
    if req.get("niso_approved_by"):
        st.write(f"**Final Approval by:** {req.get('niso_approved_by')} on {req.get('niso_approved_date')}")
    else:
        st.write("Not reached yet.")

if show_link and req.get("link_token"):
    link_url = f"{APP_BASE_URL}/fill-permit?pg_token={req['link_token']}"
    st.caption(f"Fill link (valid until {req.get('link_expires_at')}):")
    st.code(link_url, language=None)
