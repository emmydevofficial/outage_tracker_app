"""Incident & Outage Request app -- standalone Streamlit app (router).

Own database (DATABASE_INCIDENT_URL), own users table, own login screen,
cross-linked to the 33kV Load & Outage Analytics app and the TCN 330kV/
132kV Outage Manager app.

Navigation is built explicitly with st.navigation()/st.Page() -- the menu
sits in the sidebar. Admin-only pages are simply left out of the menu for
operators (not shown as "access denied"). The page scripts live in
views/, NOT pages/, so there's no second auto-generated menu.

Outage Request, Incident Report, and Daily Max/Min are all wired up, each
with its own table and its own pair of views.
"""
import streamlit as st
from dotenv import load_dotenv

load_dotenv()

st.set_page_config(page_title="Incident & Outage Request", page_icon="📋", layout="wide")

from auth import login, is_admin
from branding import inject_css

login()
inject_css()

# The OF.1 magic link (?pg_token=...) is reached by someone with no account
# at all -- login() already bypasses the login gate for it; here we also
# skip the normal role-based menu entirely and show just the one page, with
# no sidebar navigation, rather than exposing every page's title to a
# person who isn't logged in.
if "pg_token" in st.query_params:
    st.navigation(
        [st.Page("views/fill_protection_guarantee.py", title="Fill Protection Guarantee", url_path="fill-permit")],
        position="hidden",
    ).run()
    st.stop()

_FILL_PG = st.Page("views/fill_protection_guarantee.py", title="Fill Protection Guarantee",
                    icon=":material/edit_document:", url_path="fill-permit")
_CREATE_PG_LINK = st.Page("views/create_protection_guarantee_link.py", title="Create PG Link", icon=":material/link:")
_TCN_QUEUE = st.Page("views/review_protection_guarantee_tcn.py", title="TCN Review Queue", icon=":material/fact_check:")
_NISO_QUEUE = st.Page("views/review_protection_guarantee_niso.py", title="NISO Final Approval", icon=":material/verified:")
_ALL_PG = st.Page("views/all_protection_guarantee_requests.py", title="All PG Requests", icon=":material/list_alt:")

role = st.session_state.get("role")
nav = {}

if role == "tcn_technical":
    # Only their own form/history -- nothing from the original app, nothing
    # from the TCN/NISO side of this workflow.
    nav["Protection Guarantee"] = [_FILL_PG]
elif role in ("tcn_operator", "tcn_operator_super"):
    # _FILL_PG is appended (not first) so Create PG Link stays their default
    # landing page -- they only land on _FILL_PG via the "Fill it myself
    # now" button's st.switch_page(), which needs it registered in their
    # nav to be reachable at all, same reason tcn_technical has it above.
    nav["Protection Guarantee"] = [_CREATE_PG_LINK, _TCN_QUEUE, _ALL_PG, _FILL_PG]
elif role == "niso_operator":
    nav["Protection Guarantee"] = [_NISO_QUEUE, _ALL_PG]
elif is_admin():
    nav["Menu"] = [
        st.Page("views/home.py", title="Home", icon=":material/home:", default=True),
        st.Page("views/pull_data.py", title="Pull Data", icon=":material/sync:"),
    ]
    nav["Outage Request"] = [
        st.Page("views/outage_requests.py", title="Outage Requests", icon=":material/list_alt:"),
        st.Page("views/analysis.py", title="Outage Request Analysis", icon=":material/analytics:"),
    ]
    nav["Incident Report"] = [
        st.Page("views/incident_reports.py", title="Incident Reports", icon=":material/report:"),
        st.Page("views/incident_analysis.py", title="Incident Report Analysis", icon=":material/analytics:"),
    ]
    nav["Daily Max/Min"] = [
        st.Page("views/daily_max_min.py", title="Daily Max/Min", icon=":material/monitoring:"),
        st.Page("views/daily_max_min_analysis.py", title="Daily Max/Min Analysis", icon=":material/analytics:"),
    ]
    nav["Protection Guarantee"] = [_FILL_PG, _CREATE_PG_LINK, _TCN_QUEUE, _NISO_QUEUE, _ALL_PG]
    nav["Admin"] = [
        st.Page("views/web_app_settings.py", title="Web App Settings", icon=":material/settings:"),
        st.Page("views/users.py", title="Users", icon=":material/group:"),
        st.Page("views/activity_log.py", title="Activity Log", icon=":material/history:"),
    ]
else:
    # plain 'operator' -- the original app only, no Protection Guarantee
    # (that workflow belongs to the roles above, not general data-entry staff).
    nav["Menu"] = [
        st.Page("views/home.py", title="Home", icon=":material/home:", default=True),
        st.Page("views/pull_data.py", title="Pull Data", icon=":material/sync:"),
    ]
    nav["Outage Request"] = [
        st.Page("views/outage_requests.py", title="Outage Requests", icon=":material/list_alt:"),
        st.Page("views/analysis.py", title="Outage Request Analysis", icon=":material/analytics:"),
    ]
    nav["Incident Report"] = [
        st.Page("views/incident_reports.py", title="Incident Reports", icon=":material/report:"),
        st.Page("views/incident_analysis.py", title="Incident Report Analysis", icon=":material/analytics:"),
    ]
    nav["Daily Max/Min"] = [
        st.Page("views/daily_max_min.py", title="Daily Max/Min", icon=":material/monitoring:"),
        st.Page("views/daily_max_min_analysis.py", title="Daily Max/Min Analysis", icon=":material/analytics:"),
    ]

st.navigation(nav).run()
