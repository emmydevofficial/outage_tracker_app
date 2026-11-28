"""Pure calculation helpers for the OF.1 Protection Guarantee workflow --
no Streamlit, no database. File-number formatting (the actual numbering
comes from a Postgres sequence in db.py; this just formats it) and the
Working Time / Apparatus Outage time math the TCN operator's review
screen shows live as they type.
"""
from __future__ import annotations

import datetime as dt

PERMIT_TYPES = {"WP": "Work Permit", "WTP": "Work and Test Permit", "SG": "Station Guarantee"}
DEFAULT_SWITCHING_TIME_MINUTES = 10


def format_file_number(permit_type: str, seq_number: int) -> str:
    """e.g. format_file_number("WP", 1) -> "OF1/APG/WP/000001"."""
    if permit_type not in PERMIT_TYPES:
        raise ValueError(f"unknown permit_type: {permit_type!r}")
    return f"OF1/APG/{permit_type}/{seq_number:06d}"


def day_name(d: dt.date) -> str:
    """e.g. day_name(dt.date(2026, 11, 25)) -> "Wednesday"."""
    return d.strftime("%A")


def calculate_working_time_minutes(issued_date: dt.date, issued_at: dt.time,
                                    surrendered_date: dt.date, surrendered_at: dt.time) -> int:
    """Surrendered minus issued, in minutes -- e.g. 13:00 to 15:00 the same
    day is 120 minutes (2 hours). Dates can differ -- outages sometimes run
    several days -- so this is full date+time, not time-of-day only."""
    delta = dt.datetime.combine(surrendered_date, surrendered_at) - dt.datetime.combine(issued_date, issued_at)
    return int(delta.total_seconds() // 60)


def calculate_apparatus_outage(issued_date: dt.date, issued_at: dt.time,
                                surrendered_date: dt.date, surrendered_at: dt.time,
                                switching_time_minutes: float) -> tuple[dt.datetime, dt.datetime]:
    """(apparatus_outage_from, apparatus_outage_to) -- the working window
    padded by half the switching time on each side, as full date+time since
    the window can cross midnight. Example: 13:00-15:00 the same day with a
    10-minute switching time -> 12:55-15:05 that day."""
    half = dt.timedelta(minutes=switching_time_minutes / 2)
    from_dt = dt.datetime.combine(issued_date, issued_at) - half
    to_dt = dt.datetime.combine(surrendered_date, surrendered_at) + half
    return from_dt, to_dt


def format_minutes_as_hours(minutes: int) -> str:
    hours, rem = divmod(minutes, 60)
    if rem == 0:
        return f"{hours}h"
    return f"{hours}h {rem}m"
