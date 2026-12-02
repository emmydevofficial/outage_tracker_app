"""Stage 1 of the OF.1 Protection Guarantee workflow.

Reached three ways:
  - via the magic link (?pg_token=...) -- no login, time-limited, exactly
    one request per link.
  - by a logged-in tcn_technical account with no token in the URL -- a
    simple read-only list of their own requests and statuses, so they can
    follow up without needing the link again.
  - by a TCN operator/admin who just clicked "Fill it myself now" on
    Create Protection Guarantee Request -- st.session_state["pg_fill_request_id"]
    carries the request to fill, no token needed since they're already
    logged in and it's their own request.
"""
import datetime as dt

import streamlit as st

import db
from activity_log import log_activity
from auth import is_admin, is_tcn_operator
from branding import one_indexed, page_header
from email_utils import notify_pg_submitted
from protection_guarantee import PERMIT_TYPES, day_name, is_valid_email, join_cc_emails, split_cc_emails

page_header("Fill Protection Guarantee (OF.1)", "Application for Protection Guarantee")

token = st.query_params.get("pg_token")
self_fill_id = st.session_state.get("pg_fill_request_id")

if not token and not self_fill_id:
    if st.session_state.get("role") == "tcn_technical":
        mine = db.list_protection_guarantee(technical_username=st.session_state.get("username"))
        if mine.empty:
            st.info("No Protection Guarantee requests yet — ask your TCN operator for a link.")
        else:
            st.dataframe(one_indexed(mine[[
                "file_number", "permit_type", "station_name", "status", "created_at",
            ]].rename(columns={
                "file_number": "File No.", "permit_type": "Type", "station_name": "Station",
                "status": "Status", "created_at": "Created",
            })), use_container_width=True)
    else:
        st.info("This page is reached through a Protection Guarantee link, or via 'Fill it myself now' on Create Protection Guarantee Request.")
    st.stop()

db.expire_overdue_links()

if token:
    req = db.get_protection_guarantee_by_token(token)
    if req is None:
        st.error("This link is not valid.")
        st.stop()
else:
    if not (is_admin() or is_tcn_operator()):
        st.error("⛔ This request isn't yours to fill.")
        st.stop()
    req = db.get_protection_guarantee(self_fill_id)
    if req is None:
        st.error("This request no longer exists.")
        del st.session_state["pg_fill_request_id"]
        st.stop()

if req["status"] == "expired":
    st.error("This link has expired. Ask your TCN operator for a new one.")
    st.stop()
if req["status"] != "awaiting_technical":
    st.info(
        f"This request has already moved on to the next stage "
        f"({req['status'].replace('_', ' ')}) — no further action needed here."
    )
    st.stop()

tech = db.get_user(req["technical_username"]) or {}
st.caption(f"Filling as: {tech.get('name', req['technical_username'])} "
           f"({tech.get('email') or 'no email on file'}) — Region: {req['region']}")

if req.get("tcn_rejection_note"):
    st.warning(f"Sent back by the TCN operator for correction: {req['tcn_rejection_note']}")

st.markdown("**Issued at**")
c1, c2 = st.columns(2)
issued_date = c1.date_input(
    "Date", value=req.get("issued_date") or dt.date.today(), key="issued_date_input")
issued_at_time = c2.time_input(
    "Time", value=req.get("issued_at_time") or dt.time(8, 0), key="issued_time_input")
st.caption(f"Day: {day_name(issued_date)}")

st.markdown("**Surrendered at**")
c3, c4 = st.columns(2)
surrendered_date = c3.date_input(
    "Date", value=req.get("surrendered_date") or issued_date, key="surrendered_date_input")
surrendered_at_time = c4.time_input(
    "Time", value=req.get("surrendered_at_time") or dt.time(17, 0), key="surrendered_time_input")

locked_email = (req.get("requester_email") or "").strip()
existing_cc = split_cc_emails(req.get("requester_email_cc"))

with st.form("stage1_form"):
    st.markdown("**Notification Email(s)**")
    st.caption("Submitted, reviewed, and approved notifications all go here. At least one email is required.")
    ec1, ec2, ec3 = st.columns(3)
    if locked_email:
        ec1.text_input("Email 1 (set when this request was created)", value=locked_email, disabled=True)
        email_1 = locked_email
    else:
        email_1 = ec1.text_input("Email 1 (required)")
    email_2 = ec2.text_input("Email 2 (optional, CC)", value=existing_cc[0] if len(existing_cc) > 0 else "")
    email_3 = ec3.text_input("Email 3 (optional, CC)", value=existing_cc[1] if len(existing_cc) > 1 else "")

    permit_type = st.selectbox(
        "For a", options=list(PERMIT_TYPES.keys()),
        format_func=lambda k: f"{k} — {PERMIT_TYPES[k]}",
    )
    station_name = st.text_input("Name of Station", value=req.get("station_name") or "")

    st.markdown("**To be Issued to**")
    c3, c4, c5 = st.columns(3)
    issued_to_name = c3.text_input("Man or Station Name", value=req.get("issued_to_name") or "")
    issued_to_title = c4.text_input("Title", value=req.get("issued_to_title") or "")
    issued_to_department = c5.text_input("Department", value=req.get("issued_to_department") or "")

    description_of_work = st.text_area(
        "Description of Apparatus, Work, Tests and any Dangers unknown to the Issuer",
        value=req.get("description_of_work") or "")
    additional_apparatus = st.text_area(
        "Additional Apparatus for safe working space", value=req.get("additional_apparatus") or "")

    c6, c7 = st.columns(2)
    advanced_request_by = c6.text_input("Advanced request by", value=req.get("advanced_request_by") or "")
    advanced_request_date = c7.date_input("Date", value=req.get("advanced_request_date") or dt.date.today(), key="adv_req_date")

    c8, c9 = st.columns(2)
    applicant_signature_name = c8.text_input(
        "Signature of Applicant (type your full name)", value=req.get("applicant_signature_name") or "")
    applicant_signature_date = c9.date_input("Date", value=dt.date.today(), key="sig_date")

    submitted = st.form_submit_button("Submit", type="primary")

if submitted:
    cc_emails = [e for e in (email_2, email_3) if e and e.strip()]
    if not is_valid_email(email_1):
        st.error("Email 1 is required and must be a valid email address.")
    elif any(not is_valid_email(e) for e in cc_emails):
        st.error("Email 2/3 must be valid email addresses, or left blank.")
    elif not station_name or not issued_to_name or not applicant_signature_name:
        st.error("Station, 'To be Issued to' name, and your typed signature name are required.")
    elif dt.datetime.combine(surrendered_date, surrendered_at_time) <= dt.datetime.combine(issued_date, issued_at_time):
        st.error("'Surrendered at' must be after 'Issued at'.")
    else:
        file_number = db.submit_protection_guarantee_stage1(
            req["request_id"], permit_type=permit_type, station_name=station_name,
            issued_day=day_name(issued_date), issued_date=issued_date, issued_at_time=issued_at_time,
            surrendered_date=surrendered_date, surrendered_at_time=surrendered_at_time,
            issued_to_name=issued_to_name,
            issued_to_title=issued_to_title, issued_to_department=issued_to_department,
            description_of_work=description_of_work, additional_apparatus=additional_apparatus,
            advanced_request_by=advanced_request_by, advanced_request_date=advanced_request_date,
            applicant_signature_name=applicant_signature_name, applicant_signature_date=applicant_signature_date,
            requester_email=email_1.strip(), requester_email_cc=join_cc_emails(cc_emails),
        )
        log_activity("protection_guarantee_stage1_submit",
                     f"{file_number} submitted by {req['technical_username']}")
        notify_pg_submitted(email_1.strip(), file_number, station_name, cc=cc_emails or None)
        if "pg_fill_request_id" in st.session_state:
            del st.session_state["pg_fill_request_id"]
        st.success(f"Submitted! File No. **{file_number}**. The TCN operator will review it next.")
        st.balloons()
