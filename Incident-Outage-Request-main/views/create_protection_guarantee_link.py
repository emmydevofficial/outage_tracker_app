"""TCN Operator: start a new OF.1 Protection Guarantee request, either by
sending a technical-staff member a magic link (emailed to them directly)
or by filling Stage 1 themselves right now -- for when the operator
doesn't want to hand it off to a registered technical-staff account at
all."""
import datetime as dt
import os
import secrets

import streamlit as st

import db
from auth import current_region, pg_sees_all_regions, require_tcn_operator
from activity_log import log_activity
from branding import one_indexed, page_header
from email_utils import notify_pg_link_created
from protection_guarantee import is_valid_email

APP_BASE_URL = os.getenv("INCIDENT_APP_BASE_URL", "http://93.127.137.148:8503")
ALL_REGIONS = ["ABUJA", "BAUCHI", "BENIN", "ENUGU", "KADUNA", "KANO", "LAGOS", "OSOGBO", "PORTHARCOURT", "SHIRORO"]

page_header("Create Protection Guarantee Request", "OF.1 · Send a link, or fill it yourself")
require_tcn_operator()

db.expire_overdue_links()

region = st.selectbox("Region", ALL_REGIONS) if pg_sees_all_regions() else current_region()
if not region:
    st.error("Your account has no region set — ask an admin to fix this.")
    st.stop()
st.caption(f"Region: **{region}**")

mode = st.radio(
    "Who will fill this request?",
    ["Send a link to technical staff", "Fill it myself now"],
    horizontal=True, key="pg_create_mode",
)

if mode == "Send a link to technical staff":
    staff_df = db.list_technical_staff(region=region)
    if staff_df.empty:
        st.warning(
            f"No technical-staff accounts registered for {region} yet. "
            "Create one under Users (Admin) with role 'tcn_technical'."
        )
        st.stop()

    staff_lookup = staff_df.set_index("username")

    with st.form("create_link"):
        staff_choice = st.selectbox(
            "Technical staff", options=staff_df["username"],
            format_func=lambda u: f"{staff_lookup.loc[u, 'name']} ({u})",
        )
        requester_email = st.text_input(
            "Email to send the link to",
            help="Required -- the fill link is emailed here, and this address shows up (locked) on the form itself.",
        )
        window_minutes = st.number_input("Link valid for (minutes)", min_value=10, max_value=480, value=60, step=10)
        if st.form_submit_button("Create Link & Send Email", type="primary"):
            if not is_valid_email(requester_email):
                st.error("Enter a valid email address — it's required so the link can be sent.")
            else:
                requester_email = requester_email.strip()
                token = secrets.token_urlsafe(24)
                expires_at = dt.datetime.now() + dt.timedelta(minutes=int(window_minutes))
                request_id = db.create_protection_guarantee(
                    region=region, technical_username=staff_choice,
                    created_by=st.session_state.get("username"), link_token=token, expires_at=expires_at,
                    requester_email=requester_email,
                )
                log_activity(
                    "create_protection_guarantee",
                    f"Created request #{request_id} for {staff_choice} ({requester_email}), region {region}, valid {window_minutes} min",
                )
                link_url = f"{APP_BASE_URL}/fill-permit?pg_token={token}"
                sent = notify_pg_link_created(requester_email, link_url, region, expires_at)
                st.session_state["_last_pg_link"] = dict(
                    request_id=request_id, token=token, expires_at=expires_at,
                    staff=staff_choice, email=requester_email, sent=sent,
                )
                st.rerun()

    if "_last_pg_link" in st.session_state:
        info = st.session_state["_last_pg_link"]
        link_url = f"{APP_BASE_URL}/fill-permit?pg_token={info['token']}"
        st.success(f"Link created for request #{info['request_id']}.")
        if info["sent"]:
            st.caption(f"✅ Emailed to {info['email']}.")
        else:
            st.warning(f"Couldn't email {info['email']} — copy the link below and send it yourself.")
        st.code(link_url, language=None)
        st.caption(f"Valid until {info['expires_at']:%Y-%m-%d %H:%M}.")

    st.subheader("Links awaiting a technical-staff response")
    pending = db.list_protection_guarantee(status="awaiting_technical", region=None if pg_sees_all_regions() else region)
    if pending.empty:
        st.caption("None right now.")
    else:
        pending = pending.copy()
        pending["link"] = pending["link_token"].apply(lambda t: f"{APP_BASE_URL}/fill-permit?pg_token={t}")
        st.dataframe(
            one_indexed(pending[[
                "request_id", "technical_username", "requester_email", "created_at", "link_expires_at", "link",
            ]].rename(columns={
                "request_id": "ID", "technical_username": "Technical Staff", "requester_email": "Email",
                "created_at": "Created", "link_expires_at": "Link Expires",
            })),
            use_container_width=True,
            column_config={"link": st.column_config.LinkColumn("Fill Link", display_text="Open")},
        )
        st.caption("The link still works even before it expires — resend it to the technical staff any time.")

else:  # Fill it myself now
    st.caption(
        "You'll fill the Stage 1 form yourself, right now, instead of handing it off. "
        "No technical-staff account is needed for this — it'll be recorded under your own username."
    )
    if st.button("Start Filling Now", type="primary"):
        token = secrets.token_urlsafe(24)
        expires_at = dt.datetime.now() + dt.timedelta(hours=24)
        username = st.session_state.get("username")
        request_id = db.create_protection_guarantee(
            region=region, technical_username=username, created_by=username,
            link_token=token, expires_at=expires_at, requester_email=None,
        )
        log_activity("create_protection_guarantee", f"Created request #{request_id} to fill directly, region {region}")
        st.session_state["pg_fill_request_id"] = request_id
        st.switch_page("views/fill_protection_guarantee.py")
