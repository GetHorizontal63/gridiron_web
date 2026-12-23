"""Waiver timing. Pure functions: no database, no clock (callers pass `now`).

A waiver run happens on certain weekdays at a set hour in the league's time zone. A dropped player becomes available
at the first run at or after (drop time + waiver hours). All timestamps stored in the database are UTC; the league's
local time only matters for deciding which instant "11:00 on a Friday" is, including across daylight-saving changes.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo


def parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def run_times_between(start: datetime, end: datetime, days: list[int], hour: int, tz: str) -> list[datetime]:
    """Every waiver run in (start, end], as UTC datetimes, in order."""
    zone = ZoneInfo(tz)
    local_start = start.astimezone(zone)
    out: list[datetime] = []
    day = local_start.date() - timedelta(days=1)
    last_day = end.astimezone(zone).date() + timedelta(days=1)
    while day <= last_day:
        if day.weekday() in days:
            run = datetime(day.year, day.month, day.day, hour, 0, tzinfo=zone).astimezone(timezone.utc)
            if start < run <= end:
                out.append(run)
        day += timedelta(days=1)
    return sorted(out)


def next_run(after: datetime, days: list[int], hour: int, tz: str) -> datetime:
    """The first waiver run strictly after `after`."""
    if not days:
        raise ValueError("no waiver process days configured")
    step = timedelta(days=8)
    return run_times_between(after, after + step, days, hour, tz)[0]


def waiver_available_at(dropped_at: datetime, waiver_hours: int, days: list[int], hour: int, tz: str) -> datetime:
    """When a player dropped at `dropped_at` clears waivers: the first run at or after the waiver period ends."""
    earliest = dropped_at + timedelta(hours=waiver_hours)
    # next_run is strictly after its argument, so step back a hair to allow a run exactly at `earliest`
    return next_run(earliest - timedelta(microseconds=1), days, hour, tz)
