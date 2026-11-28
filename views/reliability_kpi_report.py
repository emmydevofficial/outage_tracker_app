"""
### FILE: views/reliability_kpi_report.py
Computes SAIDI, SAIFI, CAIDI approximations. Requires customers served per station to compute accurate indices.
This sample assumes a 'customers' column is NOT available, so it shows station-level outage summary.
"""

import streamlit as st
from utils.auth import filter_to_user_region
import pandas as pd
from utils.db import read_outages, read_tcn_sla_compliance, read_tariff_rates, read_tariff_settings
from utils.branding import page_header, TCN_COLORS, TCN_CHART_LAYOUT, _style_chart, one_indexed, kpi_card, kpi_grid
from utils.tariff import get_tariff_rate
from datetime import date, timedelta
import plotly.express as px


page_header("Reliability KPI Report", "33kV Feeder Network · SAIDI/SAIFI & SLA Compliance")

today = date.today()
start_default = today - timedelta(days=30)
date_range = st.date_input("Select date range", value=[start_default, today], key="reliability_dates")
if not isinstance(date_range, (list, tuple)) or len(date_range) != 2:
    st.info("Pick a start and end date.")
    st.stop()
start_date, end_date = date_range

out_df = read_outages(str(start_date), str(end_date))
out_df = filter_to_user_region(out_df)
if out_df.empty:
    st.warning("No outage records for this range")
    st.stop()

# ensure last_load is numeric so load loss can be calculated reliably
out_df['last_load'] = pd.to_numeric(out_df['last_load'], errors='coerce')

# some rows have party_responsible stored with stray leading/trailing
# whitespace (e.g. " TCN" instead of "TCN") -- left as-is, this splits
# into two separate columns wherever the table is pivoted by party
# (one of them near-empty) and silently excludes those rows from any
# exact `== 'TCN'` filter, understating the exceedance/cost figures below.
out_df['party_responsible'] = out_df['party_responsible'].astype(str).str.strip()

# filtering controls
col1, col2, col3, col4 = st.columns(4)
region_sel = col1.selectbox("Region", options=["All"] + sorted(out_df["region"].dropna().unique()))
if region_sel != "All":
    out_df = out_df[out_df["region"] == region_sel]

disco_sel = col2.selectbox("Disco", options=["All"] + sorted(out_df["disco"].dropna().unique()))
if disco_sel != "All":
    out_df = out_df[out_df["disco"] == disco_sel]

area_sel = col3.selectbox("Area", options=["All"] + sorted(out_df["area"].dropna().unique()))
if area_sel != "All":
    out_df = out_df[out_df["area"] == area_sel]

station_sel = col4.selectbox("Station", options=["All"] + sorted(out_df["station"].dropna().unique()))
if station_sel != "All":
    out_df = out_df[out_df["station"] == station_sel]

# station outage summary
out_df['start_ts'] = pd.to_datetime(out_df['date_off'].astype(str) + ' ' + out_df['time_off'].astype(str), errors='coerce')
out_df['end_ts'] = pd.to_datetime(out_df['date_on'].astype(str) + ' ' + out_df['time_on'].astype(str), errors='coerce')
out_df['duration_min'] = (out_df['end_ts'] - out_df['start_ts']).dt.total_seconds() / 60.0

# Monthly-clipped duration: clips start/end timestamps to calendar month boundaries.
# This ensures cross-month outages (e.g. trip on Feb-28 22:00, restored Mar-01 09:30)
# only count the hours that fall within the month(s) covered by the selected date range.
#   → Viewing March only  → 9.5 hrs  (clipped start = Mar-01 00:00)
#   → Viewing February only → 2.0 hrs  (clipped end   = Feb-28 23:59:59)
#   → Viewing both months  → 11.5 hrs (no clipping needed, full duration counted)
month_start = pd.Timestamp(start_date.replace(day=1))                          # 1st of start month 00:00
import calendar
last_day = calendar.monthrange(end_date.year, end_date.month)[1]
month_end = pd.Timestamp(end_date.replace(day=last_day)) + pd.Timedelta(days=1)  # 1st of next month (exclusive)

out_df['clipped_start'] = out_df['start_ts'].clip(lower=month_start, upper=month_end)
out_df['clipped_end']   = out_df['end_ts'].clip(lower=month_start, upper=month_end)
out_df['duration_min_clipped'] = (out_df['clipped_end'] - out_df['clipped_start']).dt.total_seconds() / 60.0
out_df['duration_min_clipped'] = out_df['duration_min_clipped'].clip(lower=0)  # guard against negatives

# compute load loss from outage duration and last_read load
out_df['duration_hr'] = out_df['duration_min'] / 60.0
out_df['duration_hr_clipped'] = out_df['duration_min_clipped'] / 60.0
out_df['load_loss_mwh'] = out_df['duration_hr'] * out_df['last_load']
out_df['load_loss_mwh_clipped'] = out_df['duration_hr_clipped'] * out_df['last_load']

station_summary = out_df.groupby('station').agg(
    outages_count=('id', 'count'),
    total_outage_min=('duration_min', 'sum'),
    total_load_loss_mwh=('load_loss_mwh', 'sum')
).reset_index().sort_values('total_outage_min', ascending=False)

station_summary['avg_outage_min'] = station_summary['total_outage_min'] / station_summary['outages_count']
station_summary['outage_hour'] = station_summary['total_outage_min'] / 60.0
station_summary['avg_load_loss_mwh'] = station_summary['total_load_loss_mwh'] / station_summary['outages_count']

st.dataframe(one_indexed(station_summary))

fig = px.bar(station_summary.head(20), x='station', y='total_outage_min', title='Top stations by total outage minutes', color_discrete_sequence=TCN_COLORS)
fig.update_layout(**TCN_CHART_LAYOUT)
_style_chart(fig)
st.plotly_chart(fig, use_container_width=True)

st.subheader("📊 Outage Table")
feeder_summary = out_df.groupby('feeder_33kv').agg(
    outages_count=('id', 'count'),
    total_outage_min=('duration_min', 'sum'),
    total_load_loss_mwh=('load_loss_mwh', 'sum')
).reset_index().sort_values('total_outage_min', ascending=False)

feeder_summary['avg_outage_hrs'] = feeder_summary['total_outage_min'] / feeder_summary['outages_count'] / 60.0
feeder_summary['outage_hrs'] = feeder_summary['total_outage_min'] / 60.0
feeder_summary['avg_load_loss_mwh'] = feeder_summary['total_load_loss_mwh'] / feeder_summary['outages_count']
feeder_summary = feeder_summary.drop(columns=["total_outage_min"])

st.dataframe(one_indexed(feeder_summary))

st.subheader("📊 Outage Table By Party Responsible")

# determine number of days in the selected range (inclusive)
days_span = (end_date - start_date).days + 1

# pivot by station and feeder so that we can join back against SLA data
# NOTE: uses duration_min_clipped so cross-month outages only count hours within the selected date range
feeder_party_pivot = out_df.groupby(['station','feeder_33kv', 'party_responsible']).agg(
    total_outage_hour=('duration_min_clipped', lambda x: x.sum() / 60),
    total_load_loss_mwh=('load_loss_mwh_clipped', 'sum')
).reset_index().pivot_table(
    index=['station','feeder_33kv'],
    columns='party_responsible',
    values=['total_outage_hour', 'total_load_loss_mwh'],
    aggfunc='sum',
    fill_value=0
)

# flatten multiindex columns to keep party columns readable
feeder_party_pivot.columns = [f"{metric}_{party}" for metric, party in feeder_party_pivot.columns]
feeder_party_pivot.columns.name = None
feeder_party_pivot = feeder_party_pivot.reset_index()

# merge SLA table (per day) and scale by number of days
sla = read_tcn_sla_compliance()
if not sla.empty:
    sla['maximum_outage_hours'] = sla['maximum_outage_hours'] * days_span
    sla["actual_outage_hours"] = "Yes"
    
    # Create clean columns for merge to prevent mismatch due to whitespace or casing
    feeder_party_pivot['station_clean'] = feeder_party_pivot['station'].astype(str).str.strip().str.upper()
    feeder_party_pivot['feeder_clean'] = feeder_party_pivot['feeder_33kv'].astype(str).str.strip().str.upper()
    
    sla_clean = sla.copy()
    sla_clean['station_clean'] = sla_clean['station'].astype(str).str.strip().str.upper()
    sla_clean['feeder_clean'] = sla_clean['feeder_name'].astype(str).str.strip().str.upper()
    sla_clean = sla_clean.drop(columns=['station', 'feeder_name'], errors='ignore')
    
    # Join on both station and feeder name using clean keys
    feeder_party_pivot = feeder_party_pivot.merge(
        sla_clean,
        on=['station_clean', 'feeder_clean'],
        how='left'
    )
    
    # Drop the temporary clean merge columns
    feeder_party_pivot = feeder_party_pivot.drop(columns=['station_clean', 'feeder_clean'], errors='ignore')

# Handle missing SLA compliance values
if 'maximum_outage_hours' not in feeder_party_pivot.columns:
    feeder_party_pivot['maximum_outage_hours'] = 4.0 * days_span
else:
    feeder_party_pivot['maximum_outage_hours'] = feeder_party_pivot['maximum_outage_hours'].fillna(4.0 * days_span)

if 'actual_outage_hours' not in feeder_party_pivot.columns:
    feeder_party_pivot['actual_outage_hours'] = "Assumed 4 hours/day (not in db)"
else:
    feeder_party_pivot['actual_outage_hours'] = feeder_party_pivot['actual_outage_hours'].fillna("Assumed 4 hours/day (not in db)")

# Calculate disco and tcn allowances
feeder_party_pivot['max_hours_disco'] = feeder_party_pivot['maximum_outage_hours'] * 0.7
feeder_party_pivot['max_hours_tcn'] = feeder_party_pivot['maximum_outage_hours'] * 0.3

# Ensure the dynamic total_outage_hour_TCN column exists and default to zero when absent
if 'total_outage_hour_TCN' not in feeder_party_pivot.columns:
    feeder_party_pivot['total_outage_hour_TCN'] = 0.0
else:
    feeder_party_pivot['total_outage_hour_TCN'] = feeder_party_pivot['total_outage_hour_TCN'].fillna(0.0)

# Compute the remaining/available hours for TCN
feeder_party_pivot['available_outage_hours_tcn'] = (
    feeder_party_pivot['max_hours_tcn'] - feeder_party_pivot['total_outage_hour_TCN']
)

feeder_party_pivot.columns.name = None  # clean up column name
# reset_index may introduce an unwanted 'index' column; drop it if present
feeder_party_pivot = feeder_party_pivot.reset_index(drop=True)

# filtering options for available outage hours
status_choice = st.selectbox(
    "Show rows where TCN availability is", 
    options=["All","Positive (≥0)","Negative (<0)"],
    index=0
)

filtered = feeder_party_pivot.copy()
if status_choice == "Positive (≥0)":
    filtered = filtered[filtered['available_outage_hours_tcn'] >= 0]
elif status_choice == "Negative (<0)":
    filtered = filtered[filtered['available_outage_hours_tcn'] < 0]

# sort by the last column (available outage hours for TCN), worst first --
# the most negative value is the station/feeder furthest over its available
# outage duration, ascending order puts that at the top
filtered = filtered.sort_values('available_outage_hours_tcn', ascending=True)

# filtering/sorting above leaves gaps in the row index (e.g. 0, 2, 5, 7 ...)
# -- give the displayed table a clean, contiguous, 1-based row count instead
filtered = one_indexed(filtered)

# apply color styling to available hours column (green if positive, red if negative)
def style_available_hours(val):
    if val > 0:
        return 'color: green'
    elif val < 0:
        return 'color: red'
    else:
        return ''

styler = filtered.style.map(
    style_available_hours,
    subset=['available_outage_hours_tcn']
)

st.dataframe(styler)

st.subheader("💰 TCN Outage Hours Exceedance — Estimated Cost")
st.caption(
    "Stations/feeders where TCN has used more than its available outage "
    "duration. Cost is estimated using each outage event's own recorded load, "
    "counting only the hours after TCN's available outage duration was "
    "exhausted -- not a flat multiply of the whole period's load loss."
)

exceedance_df = feeder_party_pivot[feeder_party_pivot['available_outage_hours_tcn'] < 0].copy()

if exceedance_df.empty:
    st.info("No station/feeder exceeded TCN's available outage duration for this period.")
else:
    tcn_events = out_df[out_df['party_responsible'] == 'TCN'].sort_values(['clipped_start', 'id'])
    grouped_events = {key: g for key, g in tcn_events.groupby(['station', 'feeder_33kv'])}

    def _excess_load_loss_mwh(station, feeder, max_hours):
        group = grouped_events.get((station, feeder))
        if group is None or group.empty:
            return 0.0
        running = 0.0
        excess_mwh = 0.0
        for _, ev in group.iterrows():
            hours = ev['duration_hr_clipped']
            hours = 0.0 if pd.isna(hours) else float(hours)
            load = ev['last_load']
            load = 0.0 if pd.isna(load) else float(load)
            new_running = running + hours
            if running >= max_hours:
                excess_this = hours
            elif new_running > max_hours:
                excess_this = new_running - max_hours
            else:
                excess_this = 0.0
            excess_mwh += excess_this * load
            running = new_running
        return excess_mwh

    exceedance_df['excess_hours'] = -exceedance_df['available_outage_hours_tcn']
    exceedance_df['excess_load_loss_mwh'] = exceedance_df.apply(
        lambda r: _excess_load_loss_mwh(r['station'], r['feeder_33kv'], r['max_hours_tcn']), axis=1
    )
    exceedance_df['excess_load_loss_kwh'] = exceedance_df['excess_load_loss_mwh'] * 1000

    # rate varies by disco + feeder band (fetched once, then looked up per row)
    _rates_df = read_tariff_rates()
    _default_rate = read_tariff_settings()
    exceedance_df['tariff_rate_ngn_per_kwh'] = exceedance_df.apply(
        lambda r: get_tariff_rate(r.get('disco'), r.get('feeder_band'), _rates_df, _default_rate), axis=1
    )
    exceedance_df['estimated_cost_ngn'] = exceedance_df['excess_load_loss_kwh'] * exceedance_df['tariff_rate_ngn_per_kwh']

    total_cost = exceedance_df['estimated_cost_ngn'].sum()
    kpi_grid([
        kpi_card("Feeders Over Available Outage Duration", f"{len(exceedance_df)}", "", "alert", "#c81e28"),
        kpi_card("Total Excess Hours", f"{exceedance_df['excess_hours'].sum():.1f}", "hrs", "clock", "#956400"),
        kpi_card("Total Excess Load Loss", f"{exceedance_df['excess_load_loss_mwh'].sum():.2f}", "MWh", "bolt", "#1e3a7a"),
    ])
    kpi_grid([
        kpi_card("Estimated Total Cost", f"₦{total_cost:,.2f}", "", "chart", "#c81e28"),
    ])

    display_df = exceedance_df[[
        'station', 'feeder_33kv', 'total_outage_hour_TCN', 'max_hours_tcn',
        'excess_hours', 'excess_load_loss_mwh', 'tariff_rate_ngn_per_kwh', 'estimated_cost_ngn',
    ]].rename(columns={
        'station': 'Station', 'feeder_33kv': 'Feeder',
        'total_outage_hour_TCN': 'TCN Outage Hours', 'max_hours_tcn': 'TCN Available Outage Duration (hrs)',
        'excess_hours': 'Excess Hours', 'excess_load_loss_mwh': 'Excess Load Loss (MWh)',
        'tariff_rate_ngn_per_kwh': 'Tariff Rate (₦/kWh)', 'estimated_cost_ngn': 'Estimated Cost (₦)',
    }).sort_values('Estimated Cost (₦)', ascending=False)

    st.dataframe(
        one_indexed(display_df),
        use_container_width=True,
        column_config={
            "TCN Outage Hours": st.column_config.NumberColumn(format="%,.2f"),
            "TCN Available Outage Duration (hrs)": st.column_config.NumberColumn(format="%,.2f"),
            "Excess Hours": st.column_config.NumberColumn(format="%,.2f"),
            "Excess Load Loss (MWh)": st.column_config.NumberColumn(format="%,.2f"),
            "Tariff Rate (₦/kWh)": st.column_config.NumberColumn(format="₦ %,.2f"),
            "Estimated Cost (₦)": st.column_config.NumberColumn(format="₦ %,.2f"),
        },
    )
    st.caption(
        f"Rates vary by disco + feeder band -- manage under Tariff Settings (Super Admin). "
        f"Global default: ₦{_default_rate:,.2f}/kWh."
    )

fig = px.bar(feeder_summary.head(20), x='feeder_33kv', y='outage_hrs', title='Top feeders by total outage minutes', color_discrete_sequence=TCN_COLORS)
fig.update_layout(**TCN_CHART_LAYOUT)
_style_chart(fig)
st.plotly_chart(fig, use_container_width=True)