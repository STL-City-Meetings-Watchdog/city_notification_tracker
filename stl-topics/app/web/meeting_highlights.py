#
# Copyright (C) 2026 city_notification_tracker contributors
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.

"""What is coming up: the days the splash page shows and the meetings on them."""

import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from typing import NamedTuple

from shared.city_time import CITY_TZ, is_date_only, local


class Listing(NamedTuple):
    title: str
    starts: datetime           # city-local
    all_day: bool              # the feed gave a date only
    missing_from_latest_upstream: bool  # no longer on the city's calendar
    city_id: str               # the city's Event_ID, which names the meeting's page


def is_weekend(day: date) -> bool:
    return day.weekday() >= 5  # Saturday and Sunday


def days_to_highlight(today: date) -> list[date]:
    """The days the splash page highlights, in order.

    They are the next two weekdays, starting with ``today``, and any weekend
    day among today and the two days after it. The page leaves out a weekend
    day that has no meetings; a weekday is always shown.
    """
    weekdays: list[date] = []
    day = today
    while len(weekdays) < 2:
        if not is_weekend(day):
            weekdays.append(day)
        day += timedelta(days=1)
    soon = (today + timedelta(days=n) for n in range(3))
    return sorted(weekdays + [d for d in soon if is_weekend(d)])


def _utc_text(day: date) -> str:
    """City-local midnight at the start of ``day``, as the database writes times."""
    midnight = datetime.combine(day, time(), CITY_TZ)
    return midnight.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def on_day(conn: sqlite3.Connection, day: date) -> list[Listing]:
    """The meetings that start on ``day`` in St. Louis, earliest first."""
    rows = conn.execute(
        'SELECT t.title, m.starts_at, m.missing_since, m.city_id '
        'FROM meetings m JOIN topics t ON t.id = m.id '
        'WHERE m.starts_at >= ? AND m.starts_at < ? '
        'ORDER BY m.starts_at, t.title COLLATE NOCASE, t.id',
        (_utc_text(day), _utc_text(day + timedelta(days=1))))
    listings = []
    for row in rows:
        starts = local(row['starts_at'])
        listings.append(Listing(row['title'], starts, is_date_only(starts),
                                row['missing_since'] is not None, row['city_id']))
    return listings
