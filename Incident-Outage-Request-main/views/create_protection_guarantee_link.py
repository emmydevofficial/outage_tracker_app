"""TCN Operator: create a new OF.1 Protection Guarantee magic link for a
registered technical-staff account. No permit type or file number here --
that's the technical staff's own "For a" choice on the form itself."""
import datetime as dt
import os
import secrets

import streamlit as st

import db
from auth import current_region, pg_sees_all_regions, require_tcn_operator
from activity_log import log_activity
from branding import one_indexed, page_header

APP_BASE_URL = os.getenv("INCIDENT_APP_BASE_URL", "http://93.127.137.148:8503")
ALL_REGIONS = ["ABUJA", "BAUCHI", "BENIN", "ENUGU", "KADUNA", "KANO", "LAGOS", "OSOGBO", "PORTHARCOURT", "SHIRORO"]

page_header("Create Protection Guarantee Link", "OF.1 · Send a technical staff member their filling link")
require_tcn_operator()

db.expire_overdue_links()

region = st.selectbox("Region", ALL_REGIONS) if pg_sees_all_regions() else current_region()
if not region:
    st.error("Your account has no region set — ask an admin to fix this.")
    st.stop()
st.caption(f"Region: **{region}**")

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
    window_minutes = st.number_input("Link valid for (minutes)", min_value=10, max_value=480, value=60, step=10)
    if st.form_submit_button("Create Link", type="primary"):
        token = secrets.token_urlsafe(24)
        expires_at = dt.datetime.now() + dt.timedelta(minutes=int(window_minutes))
        request_id = db.create_protection_guarantee(
            region=region, technical_username=staff_choice,
            created_by=st.session_state.get("username"), link_token=token, expires_at=expires_at,
        )
        log_activity(
            "create_protection_guarantee",
            f"Created request #{request_id} for {staff_choice}, region {region}, valid {window_minutes} min",
        )
        st.session_state["_last_pg_link"] = dict(
            request_id=request_id, token=token, expires_at=expires_at, staff=staff_choice,
        )
        st.rerun()

if "_last_pg_link" in st.session_state:
    info = st.session_state["_last_pg_link"]
    link_url = f"{APP_BASE_URL}/fill-permit?pg_token={info['token']}"
    st.success(f"Link created for request #{info['request_id']}.")
    st.code(link_url, language=None)
    staff_email = staff_lookup.loc[info["staff"], "email"] if info["staff"] in staff_lookup.index else None
    st.caption(
        f"Valid until {info['expires_at']:%Y-%m-%d %H:%M}. "
        + (f"Send this link to {staff_email}." if staff_email else "No email on file for this account yet — copy the link to them directly.")
    )

st.subheader("Links awaiting a technical-staff response")
pending = db.list_protection_guarantee(status="awaiting_technical", region=None if pg_sees_all_regions() else region)
if pending.empty:
    st.caption("None right now.")
else:
    pending = pending.copy()
    pending["link"] = pending["link_token"].apply(lambda t: f"{APP_BASE_URL}/fill-permit?pg_token={t}")
    st.dataframe(
        one_indexed(pending[[
            "request_id", "technical_username", "created_at", "link_expires_at", "link",
        ]].rename(columns={
            "request_id": "ID", "technical_username": "Technical Staff",
            "created_at": "Created", "link_expires_at": "Link Expires",
        })),
        use_container_width=True,
        column_config={"link": st.column_config.LinkColumn("Fill Link", display_text="Open")},
    )
    st.caption("The link still works even before it expires — resend it to the technical staff any time.")
