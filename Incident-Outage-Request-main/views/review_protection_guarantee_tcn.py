"""Stage 2 of the OF.1 Protection Guarantee workflow -- TCN Operator.

Can edit anything the technical staff filled in Stage 1, fills their own
section (Received by .. Apparatus Outage, Approved by), and either
forwards to NISO or sends it back to the technical staff's own link
(reopened with a fresh window, same token)."""
import datetime as dt

import streamlit as st

import db
from auth import current_region, pg_sees_all_regions, require_tcn_operator
from activity_log import log_activity
from branding import one_indexed, page_header
from email_utils import notify_niso_assigned, notify_pg_forwarded_to_niso, notify_pg_sent_back_to_technical
from protection_guarantee import (
    DEFAULT_SWITCHING_TIME_MINUTES, PERMIT_TYPES, calculate_apparatus_outage,
    calculate_working_time_minutes, day_name, format_minutes_as_hours,
    is_valid_email, join_cc_emails, resolve_notify_target, split_cc_emails,
)

page_header("Review Protection Guarantee (TCN)", "OF.1 · Stage 2 — review, edit, approve or send back")
require_tcn_operator()

db.expire_overdue_links()

region_filter = None if pg_sees_all_regions() else current_region()

fc1, fc2 = st.columns([2, 1])
date_range = fc1.date_input(
    "Applied between (optional)", value=(), key="tcn_queue_date_filter",
    help="Filters by the date the technical staff submitted the form. Leave blank to see everything pending.")
search = fc2.text_input("Search file no. / station", key="tcn_queue_search")

applied_from = applied_to = None
if isinstance(date_range, (list, tuple)) and len(date_range) == 2:
    applied_from, applied_to = date_range

queue = db.list_protection_guarantee(
    status="pending_tcn_review", region=region_filter, applied_from=applied_from, applied_to=applied_to)

if search:
    mask = (queue["file_number"].str.contains(search, case=False, na=False)
            | queue["station_name"].str.contains(search, case=False, na=False))
    queue = queue[mask].reset_index(drop=True)

if queue.empty:
    st.info("No requests waiting for TCN review matching this filter." if (applied_from or search)
            else "No requests waiting for TCN review.")
    st.stop()

display = queue[["file_number", "station_name", "region", "technical_username", "technical_submitted_at"]].rename(
    columns={"file_number": "File No.", "station_name": "Station", "region": "Region",
             "technical_username": "Technical Staff", "technical_submitted_at": "Applied"})
event = st.dataframe(
    one_indexed(display), use_container_width=True,
    on_select="rerun", selection_mode="single-row", key="tcn_queue_table",
)
selected_rows = event.selection.rows if event and event.selection else []
if not selected_rows:
    st.info(f"{len(queue)} request(s) waiting — click a row above to review it.")
    st.stop()

req = db.get_protection_guarantee(int(queue.iloc[selected_rows[0]]["request_id"]))

if req.get("niso_rejection_note"):
    st.warning(f"Sent back by NISO: {req['niso_rejection_note']}")

st.subheader(f"{req['file_number']} — {PERMIT_TYPES.get(req['permit_type'], req['permit_type'])}")

existing_cc = split_cc_emails(req.get("requester_email_cc"))

with st.expander("Stage 1 (technical staff) — edit if needed", expanded=True):
    st.markdown("**Notification Email(s)**")
    ec1, ec2, ec3 = st.columns(3)
    email_1 = ec1.text_input("Email 1 (required)", value=req.get("requester_email") or "")
    email_2 = ec2.text_input("Email 2 (optional, CC)", value=existing_cc[0] if len(existing_cc) > 0 else "")
    email_3 = ec3.text_input("Email 3 (optional, CC)", value=existing_cc[1] if len(existing_cc) > 1 else "")

    station_name = st.text_input("Name of Station", value=req.get("station_name") or "")
    c1, c2 = st.columns(2)
    with c1:
        issued_date = st.date_input("Issued at — date", value=req.get("issued_date"), key="e_issued_date")
        issued_at_time = st.time_input("Issued at — time", value=req.get("issued_at_time"), key="e_issued_time")
        st.caption(f"Day: {day_name(issued_date)}")
    with c2:
        surrendered_date = st.date_input(
            "Surrendered at — date", value=req.get("surrendered_date") or req.get("issued_date"), key="e_surrendered_date")
        surrendered_at_time = st.time_input(
            "Surrendered at — time", value=req.get("surrendered_at_time"), key="e_surrendered_time")
    c3, c4, c5 = st.columns(3)
    issued_to_name = c3.text_input("Man or Station Name", value=req.get("issued_to_name") or "")
    issued_to_title = c4.text_input("Title", value=req.get("issued_to_title") or "")
    issued_to_department = c5.text_input("Department", value=req.get("issued_to_department") or "")
    description_of_work = st.text_area(
        "Description of Apparatus, Work, Tests and any Dangers", value=req.get("description_of_work") or "")
    additional_apparatus = st.text_area(
        "Additional Apparatus for safe working space", value=req.get("additional_apparatus") or "")

st.subheader("Stage 2 — TCN Operator")
c6, c7 = st.columns(2)
received_by = c6.text_input("Received by", value=req.get("received_by") or st.session_state.get("username"))
received_date = c7.date_input("Date", value=req.get("received_date") or dt.date.today(), key="recv_date")
notes_re_outage = st.text_area("Notes Re: Outage", value=req.get("notes_re_outage") or "")

switching_time_minutes = st.number_input(
    "Switching Time (minutes)", min_value=0, max_value=120,
    value=req.get("switching_time_minutes") or DEFAULT_SWITCHING_TIME_MINUTES, step=1, key="switch_min",
)

if dt.datetime.combine(surrendered_date, surrendered_at_time) > dt.datetime.combine(issued_date, issued_at_time):
    working_time = calculate_working_time_minutes(issued_date, issued_at_time, surrendered_date, surrendered_at_time)
    outage_from, outage_to = calculate_apparatus_outage(
        issued_date, issued_at_time, surrendered_date, surrendered_at_time, switching_time_minutes)
    st.info(f"**Working Time:** {format_minutes_as_hours(working_time)}  \n"
            f"**Apparatus Outage:** {outage_from:%Y-%m-%d %H:%M} to {outage_to:%Y-%m-%d %H:%M}")
else:
    working_time = outage_from = outage_to = None
    st.error("'Surrendered at' must be after 'Issued at' — fix this above before approving.")

c8, c9, c10 = st.columns(3)
tcn_approved_by = c8.text_input("Approved by (System/Regional Manager)", value=req.get("tcn_approved_by") or "")
tcn_approved_time = c9.time_input(
    "Time", value=req.get("tcn_approved_time") or dt.datetime.now().time(), key="tcn_appr_time")
tcn_approved_date = c10.date_input("Date", value=req.get("tcn_approved_date") or dt.date.today(), key="tcn_appr_date")

niso_notify_email = st.text_input(
    "NISO Staff Email (to notify when forwarding)", value=req.get("niso_notify_email") or "",
    help="This person gets emailed directly so nothing waits unnoticed -- any NISO operator covering "
         "this region can still act on it from their own queue regardless of who's emailed.",
)

col_approve, col_reject = st.columns(2)
with col_approve:
    if st.button("✅ Approve & Forward to NISO", type="primary", use_container_width=True):
        cc_emails = [e for e in (email_2, email_3) if e and e.strip()]
        if working_time is None:
            st.error("Fix the issued/surrendered times above first.")
        elif not tcn_approved_by:
            st.error("Enter who is approving (System/Regional Manager) before forwarding.")
        elif not is_valid_email(email_1):
            st.error("Email 1 is required and must be a valid email address.")
        elif any(not is_valid_email(e) for e in cc_emails):
            st.error("Email 2/3 must be valid email addresses, or left blank.")
        elif not is_valid_email(niso_notify_email):
            st.error("Enter a valid NISO Staff Email before forwarding.")
        else:
            db.tcn_forward_to_niso(
                req["request_id"], reviewed_by=st.session_state.get("username"),
                station_name=station_name, issued_day=day_name(issued_date), issued_date=issued_date,
                issued_at_time=issued_at_time, surrendered_date=surrendered_date,
                surrendered_at_time=surrendered_at_time,
                issued_to_name=issued_to_name, issued_to_title=issued_to_title,
                issued_to_department=issued_to_department, description_of_work=description_of_work,
                additional_apparatus=additional_apparatus, received_by=received_by, received_date=received_date,
                notes_re_outage=notes_re_outage, switching_time_minutes=int(switching_time_minutes),
                working_time_minutes=working_time, apparatus_outage_from=outage_from, apparatus_outage_to=outage_to,
                tcn_approved_by=tcn_approved_by, tcn_approved_time=tcn_approved_time, tcn_approved_date=tcn_approved_date,
                requester_email=email_1.strip(), requester_email_cc=join_cc_emails(cc_emails),
                niso_notify_email=niso_notify_email.strip(),
            )
            log_activity("protection_guarantee_tcn_approve",
                         f"{req['file_number']} forwarded to NISO ({niso_notify_email.strip()})")
            notify_pg_forwarded_to_niso(email_1.strip(), req["file_number"], station_name,
                                         cc=cc_emails or None, niso_email=niso_notify_email.strip())
            notify_niso_assigned(niso_notify_email.strip(), req["file_number"], station_name, req["region"])
            st.success("Forwarded to NISO.")
            del st.session_state["tcn_queue_table"]
            st.rerun()

with col_reject:
    with st.popover("↩️ Send Back to Technical Staff", use_container_width=True):
        rejection_note = st.text_area("Reason for sending back", key="tcn_reject_note")
        reopen_minutes = st.number_input("Reopen link for (minutes)", min_value=10, max_value=480, value=60, step=10, key="reopen_min")
        if st.button("Confirm Send Back", type="primary", key="confirm_tcn_reject"):
            if not rejection_note:
                st.error("Enter a reason.")
            else:
                new_expiry = dt.datetime.now() + dt.timedelta(minutes=int(reopen_minutes))
                db.tcn_reject_to_technical(
                    req["request_id"], reviewed_by=st.session_state.get("username"),
                    rejection_note=rejection_note, new_expires_at=new_expiry,
                )
                log_activity("protection_guarantee_tcn_reject",
                             f"{req['file_number']} sent back to technical staff: {rejection_note}")
                technical_user = db.get_user(req["technical_username"])
                to, cc = resolve_notify_target(req, technical_user.get("email") if technical_user else None)
                notify_pg_sent_back_to_technical(to, req["file_number"], station_name, rejection_note, cc=cc)
                st.success("Sent back to technical staff — their link is reopened.")
                del st.session_state["tcn_queue_table"]
                st.rerun()
