"""User Management -- this app's own accounts. Admin-only (defence-in-depth;
the router leaves it out of the menu for operators). Rendered by app.py's router."""
import pandas as pd
import streamlit as st

import db
from auth import require_admin
from activity_log import log_activity
from branding import page_header, one_indexed

ALL_REGIONS = [
    "ABUJA", "BAUCHI", "BENIN", "ENUGU", "KADUNA", "KANO",
    "LAGOS", "OSOGBO", "PORTHARCOURT", "SHIRORO",
]

page_header("User Management", "Accounts for the Incident & Outage Request app")
require_admin()

ROLE_OPTIONS = ["operator", "admin", "tcn_technical", "tcn_operator", "tcn_operator_super", "niso_operator"]
REGIONLESS_ROLES = ("admin", "tcn_operator_super")

users_df = db.list_users()
display_df = users_df.copy()
display_df["region"] = display_df["region"].fillna("All")
display_df["email"] = display_df["email"].fillna("")
st.dataframe(
    one_indexed(display_df.rename(
        columns={"username": "Username", "name": "Name", "role": "Role", "region": "Region",
                 "email": "Email", "created_at": "Created"}
    )),
    use_container_width=True,
)

st.subheader("Add User")
with st.form("add_user"):
    c1, c2 = st.columns(2)
    with c1:
        uname = st.text_input("Username")
        pw = st.text_input("Password", type="password")
        email = st.text_input("Email (for Protection Guarantee notifications)")
    with c2:
        name = st.text_input("Full Name")
        role = st.selectbox("Role", ROLE_OPTIONS)
    region = st.selectbox("Region scope (non-admin roles)", ["All"] + ALL_REGIONS)
    if st.form_submit_button("Create User", type="primary"):
        if not uname or not pw:
            st.error("Username and password are required.")
        elif uname.strip() in users_df["username"].values:
            st.error("Username already exists.")
        else:
            db.create_user(
                uname.strip(), db.hash_password(pw), name or uname, role,
                None if region == "All" or role in REGIONLESS_ROLES else region,
                email.strip() or None,
            )
            log_activity("create_user", f"Created '{uname}' as {role}" + (f" ({region})" if region != "All" else ""))
            st.success(f"User '{uname}' created.")
            st.rerun()

st.subheader("Edit User")
if users_df.empty:
    st.info("No users to edit.")
else:
    edit_username = st.selectbox("Select user", users_df["username"], key="edit_user_select")
    current = users_df[users_df["username"] == edit_username].iloc[0]
    region_choices = ["All"] + ALL_REGIONS
    current_region = current["region"] if pd.notna(current["region"]) else "All"

    with st.form("edit_user_form"):
        e1, e2 = st.columns(2)
        edit_name = e1.text_input("Full Name", value=current["name"])
        edit_role = e2.selectbox("Role", ROLE_OPTIONS, index=ROLE_OPTIONS.index(current["role"]),
                                  key="edit_role_select")
        e3, e4 = st.columns(2)
        edit_region = e3.selectbox(
            "Region scope (non-admin roles)", region_choices,
            index=region_choices.index(current_region) if current_region in region_choices else 0,
            key="edit_region_select",
        )
        edit_email = e4.text_input("Email", value=current["email"] if pd.notna(current["email"]) else "")

        st.markdown("Leave password fields blank to keep the current password.")
        e5, e6 = st.columns(2)
        new_pw = e5.text_input("New Password", type="password", key="edit_pw")
        new_pw_confirm = e6.text_input("Confirm New Password", type="password", key="edit_pw_confirm")

        if st.form_submit_button("Save Changes", type="primary"):
            edit_region_value = None if edit_region == "All" or edit_role in REGIONLESS_ROLES else edit_region
            if edit_role != "admin" and current["role"] == "admin" and db.count_admins() <= 1:
                st.error("Cannot demote the last remaining Admin.")
            elif new_pw or new_pw_confirm:
                if new_pw != new_pw_confirm:
                    st.error("New password fields do not match.")
                else:
                    db.update_user(
                        edit_username, name=edit_name, role=edit_role,
                        region_explicit=True, region=edit_region_value,
                        email=edit_email.strip() or None, password_hash=db.hash_password(new_pw),
                    )
                    log_activity("update_user", f"Updated '{edit_username}' -> {edit_role}" + (f" ({edit_region_value})" if edit_region_value else "") + " + password reset")
                    st.success(f"'{edit_username}' updated (password reset).")
                    st.rerun()
            else:
                db.update_user(
                    edit_username, name=edit_name, role=edit_role,
                    region_explicit=True, region=edit_region_value, email=edit_email.strip() or None,
                )
                log_activity("update_user", f"Updated '{edit_username}' -> {edit_role}" + (f" ({edit_region_value})" if edit_region_value else ""))
                st.success(f"'{edit_username}' updated.")
                st.rerun()

st.subheader("Delete User")
me = st.session_state.get("username")
deletable = [u for u in users_df["username"] if u != me]
if deletable:
    target = st.selectbox("Select user", deletable, key="del_user")
    confirm = st.checkbox(f"I understand this will permanently delete '{target}'.", key="delete_user_confirm")
    if st.button("Delete User"):
        target_row = users_df[users_df["username"] == target].iloc[0]
        if not confirm:
            st.error("Please tick the confirmation checkbox first.")
        elif target_row["role"] == "admin" and db.count_admins() <= 1:
            st.error("Cannot delete the last remaining Admin.")
        else:
            db.delete_user(target)
            log_activity("delete_user", f"Deleted '{target}'")
            st.success(f"User '{target}' deleted.")
            st.rerun()
