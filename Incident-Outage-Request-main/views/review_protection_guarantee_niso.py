"""Stage 3 of the OF.1 Protection Guarantee workflow -- NISO Operator.

Read-only view of Stage 1 + Stage 2 (NISO doesn't edit either -- only TCN
has edit rights), plus NISO's own Final Approval. Can approve, or send it
back to the TCN operator's queue (not to the technical staff directly --
only TCN can edit the underlying fields)."""
import datetime as dt

import streamlit as st

import db
from auth import current_region, is_admin, require_niso_operator
from activity_log import log_activity
from branding import one_indexed, page_header
from email_utils import notify_pg_approved, notify_pg_sent_back_to_tcn
from protection_guarantee import PERMIT_TYPES, format_minutes_as_hours, resolve_notify_target

page_header("Final Approval (NISO)", "OF.1 · Stage 3 — final approval or send back to TCN")
require_niso_operator()

db.expire_overdue_links()

region_filter = None if is_admin() else current_region()

fc1, fc2 = st.columns([2, 1])
date_range = fc1.date_input(
    "Applied between (optional)", value=(), key="niso_queue_date_filter",
    help="Filters by the date the technical staff submitted the form. Leave blank to see everything pending.")
search = fc2.text_input("Search file no. / station", key="niso_queue_search")

applied_from = applied_to = None
if isinstance(date_range, (list, tuple)) and len(date_range) == 2:
    applied_from, applied_to = date_range

queue = db.list_protection_guarantee(
    status="pending_niso_review", region=region_filter, applied_from=applied_from, applied_to=applied_to)

if search:
    mask = (queue["file_number"].str.contains(search, case=False, na=False)
            | queue["station_name"].str.contains(search, case=False, na=False))
    queue = queue[mask].reset_index(drop=True)

if queue.empty:
    st.info("No requests waiting for NISO approval matching this filter." if (applied_from or search)
            else "No requests waiting for NISO approval.")
    st.stop()

display = queue[["file_number", "station_name", "region", "technical_username", "technical_submitted_at"]].rename(
    columns={"file_number": "File No.", "station_name": "Station", "region": "Region",
             "technical_username": "Technical Staff", "technical_submitted_at": "Applied"})
event = st.dataframe(
    one_indexed(display), use_container_width=True,
    on_select="rerun", selection_mode="single-row", key="niso_queue_table",
)
selected_rows = event.selection.rows if event and event.selection else []
if not selected_rows:
    st.info(f"{len(queue)} request(s) waiting — click a row above to review it.")
    st.stop()

req = db.get_protection_guarantee(int(queue.iloc[selected_rows[0]]["request_id"]))

st.subheader(f"{req['file_number']} — {PERMIT_TYPES.get(req['permit_type'], req['permit_type'])}")

with st.expander("Stage 1 — Technical Staff", expanded=True):
    st.write(f"**Station:** {req.get('station_name')}")
    st.write(f"**Issued at:** {req.get('issued_day')} {req.get('issued_date')}, {req.get('issued_at_time')}")
    st.write(f"**Surrendered at:** {req.get('surrendered_date') or req.get('issued_date')}, "
             f"{req.get('surrendered_at_time')}")
    st.write(f"**Issued to:** {req.get('issued_to_name')} — {req.get('issued_to_title')}, "
             f"{req.get('issued_to_department')}")
    st.write(f"**Description of Work:** {req.get('description_of_work') or '—'}")
    st.write(f"**Additional Apparatus:** {req.get('additional_apparatus') or '—'}")
    st.write(f"**Applicant:** {req.get('applicant_signature_name')} ({req.get('applicant_signature_date')})")

with st.expander("Stage 2 — TCN Operator", expanded=True):
    st.write(f"**Received by:** {req.get('received_by')} ({req.get('received_date')})")
    st.write(f"**Notes Re: Outage:** {req.get('notes_re_outage') or '—'}")
    st.write(f"**Switching Time:** {req.get('switching_time_minutes')} min")
    wt = req.get("working_time_minutes")
    st.write(f"**Working Time:** {format_minutes_as_hours(wt) if wt is not None else '—'}")
    outage_from, outage_to = req.get("apparatus_outage_from"), req.get("apparatus_outage_to")
    st.write(f"**Apparatus Outage:** "
             f"{outage_from:%Y-%m-%d %H:%M} to {outage_to:%Y-%m-%d %H:%M}" if outage_from and outage_to else "—")
    st.write(f"**Approved by (TCN):** {req.get('tcn_approved_by')} — "
             f"{req.get('tcn_approved_time')} on {req.get('tcn_approved_date')}")

st.subheader("Stage 3 — NISO Final Approval")
c1, c2 = st.columns(2)
niso_approved_by = c1.text_input("Final Approval by (System/Regional Manager)")
niso_approved_date = c2.date_input("Date", value=dt.date.today(), key="niso_appr_date")

col_approve, col_reject = st.columns(2)
with col_approve:
    if st.button("✅ Give Final Approval", type="primary", use_container_width=True):
        if not niso_approved_by:
            st.error("Enter who is giving final approval.")
        else:
            db.niso_approve(
                req["request_id"], reviewed_by=st.session_state.get("username"),
                niso_approved_by=niso_approved_by, niso_approved_date=niso_approved_date,
            )
            log_activity("protection_guarantee_niso_approve", f"{req['file_number']} given final approval")
            technical_user = db.get_user(req["technical_username"])
            to, cc = resolve_notify_target(req, technical_user.get("email") if technical_user else None)
            notify_pg_approved(to, req["file_number"], req.get("station_name"), cc=cc)
            st.success(f"{req['file_number']} approved.")
            del st.session_state["niso_queue_table"]
            st.rerun()

with col_reject:
    with st.popover("↩️ Send Back to TCN", use_container_width=True):
        rejection_note = st.text_area("Reason for sending back", key="niso_reject_note")
        if st.button("Confirm Send Back", type="primary", key="confirm_niso_reject"):
            if not rejection_note:
                st.error("Enter a reason.")
            else:
                db.niso_reject_to_tcn(
                    req["request_id"], reviewed_by=st.session_state.get("username"), rejection_note=rejection_note,
                )
                log_activity("protection_guarantee_niso_reject",
                             f"{req['file_number']} sent back to TCN: {rejection_note}")
                technical_user = db.get_user(req["technical_username"])
                to, cc = resolve_notify_target(req, technical_user.get("email") if technical_user else None)
                notify_pg_sent_back_to_tcn(to, req["file_number"], req.get("station_name"), rejection_note, cc=cc)
                st.success("Sent back to the TCN operator's queue.")
                del st.session_state["niso_queue_table"]
                st.rerun()
