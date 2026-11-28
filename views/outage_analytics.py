"""
### FILE: views/outage_analytics.py
Outage analysis page: frequency, duration, cause analysis and simple SAIDI/SAIFI approximation
"""

import streamlit as st
from utils.auth import filter_to_user_region
import pandas as pd
import plotly.express as px
from utils.db import read_outages
from utils.branding import page_header, kpi_card, kpi_grid, TCN_COLORS, TCN_CHART_LAYOUT, _style_chart
from datetime import date, timedelta


page_header("Outage Analytics", "33kV Feeder Network · Outage Cause & Duration Analysis")

today = date.today()
start_default = today - timedelta(days=30)
date_range = st.date_input("Select date range", value=[start_default, today], key="outage_dates")
if not isinstance(date_range, (list, tuple)) or len(date_range) != 2:
    st.info("Pick a start and end date.")
    st.stop()
start_date, end_date = date_range

out_df = read_outages(str(start_date), str(end_date))
out_df = filter_to_user_region(out_df)
if out_df.empty:
    st.warning("No outage records for this range")
    st.stop()

# filtering controls for region/disco/area/station/feeder
col1, col2, col3, col4, col5 = st.columns(5)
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

feeder_sel = col5.selectbox("Feeder", options=["All"] + sorted(out_df["feeder_33kv"].dropna().unique()))
if feeder_sel != "All":
    out_df = out_df[out_df["feeder_33kv"] == feeder_sel]

# Simple KPIs
num_outages = len(out_df)
# compute durations in minutes when date_on/time_on available
out_df['start_ts'] = pd.to_datetime(out_df['date_off'].astype(str) + ' ' + out_df['time_off'].astype(str), errors='coerce')
out_df['end_ts'] = pd.to_datetime(out_df['date_on'].astype(str) + ' ' + out_df['time_on'].astype(str), errors='coerce')
out_df['duration_min'] = (out_df['end_ts'] - out_df['start_ts']).dt.total_seconds() / 60.0

total_outage_minutes = out_df['duration_min'].sum(skipna=True)
avg_duration = out_df['duration_min'].mean()
avg_duration_val = 0.0 if pd.isna(avg_duration) else avg_duration

kpi_grid([
    kpi_card("Outages", f"{num_outages}", "", "alert", "#c81e28"),
    kpi_card("Total Outage Time", f"{total_outage_minutes:.1f}", "min", "clock", "#1e3a7a"),
    kpi_card("Avg Outage", f"{avg_duration_val:.1f}", "min", "clock", "#1F6C9F"),
])

# Outage cause pie
cause_cnt = out_df['outage_class'].fillna('Unknown').value_counts().reset_index()
cause_cnt.columns = ['outage_class', 'count']
fig = px.pie(cause_cnt, names='outage_class', values='count', title='Outage Causes', color_discrete_sequence=TCN_COLORS)
fig.update_layout(**TCN_CHART_LAYOUT)
st.plotly_chart(fig, use_container_width=True)

# Party responsible bar
party = out_df['party_responsible'].fillna('Unknown').value_counts().reset_index()
party.columns = ['party', 'count']
fig2 = px.bar(party, x='party', y='count', title='Party Responsible (count)', color_discrete_sequence=TCN_COLORS)
fig2.update_layout(**TCN_CHART_LAYOUT)
_style_chart(fig2)
st.plotly_chart(fig2, use_container_width=True)

# Outage frequency by feeder
feeder_cnt = out_df.groupby('feeder_33kv').size().reset_index(name='count').sort_values('count', ascending=False).head(20)
fig3 = px.bar(feeder_cnt, x='feeder_33kv', y='count', title='Top Feeders by Outage Count', color_discrete_sequence=TCN_COLORS)
fig3.update_layout(**TCN_CHART_LAYOUT)
_style_chart(fig3)
st.plotly_chart(fig3, use_container_width=True)

# Top 10 Event Indications horizontal bar chart
event_cnt = out_df['event_indication'].fillna('Unknown').value_counts().reset_index()
event_cnt.columns = ['event_indication', 'count']
event_cnt = event_cnt.head(10)

fig4 = px.bar(
    event_cnt,
    x='count',
    y='event_indication',
    orientation='h',
    title='Top 10 Event Indications',
    labels={'count': 'Count', 'event_indication': 'Event Indication'},
    color_discrete_sequence=TCN_COLORS,
)
fig4.update_layout(**TCN_CHART_LAYOUT)
_style_chart(fig4)
# Reverse category order on y-axis so the largest count is at the top
fig4.update_layout(yaxis={'categoryorder': 'total ascending'})
st.plotly_chart(fig4, use_container_width=True)