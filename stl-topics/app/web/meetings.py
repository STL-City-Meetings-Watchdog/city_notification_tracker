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

"""What a meeting's own page shows."""

import sqlite3
import urllib.parse
from datetime import datetime
from typing import NamedTuple

from shared.city_time import is_date_only, local
from shared.link_role import LinkRole

# The bill roles a meeting page shows, in the order it shows them.
BILL_ROLES = (LinkRole.ENGROSSES, LinkRole.HEARS)


class BillLink(NamedTuple):
    role: LinkRole             # one of BILL_ROLES
    number: str


class Meeting(NamedTuple):
    title: str
    starts: datetime | None    # city-local; None if the city gave no time
    all_day: bool
    missing_from_latest_upstream: bool  # no longer on the city's calendar
    url: str | None            # the city's page, if it is a web address
    bills: list[BillLink]      # those we know of
    last_fetched: datetime | None
    last_updated: datetime | None
    first_seen: datetime


def _web_url(url: str | None) -> str | None:
    """``url`` if it is safe to link to; it is scraped, so it could be anything."""
    try:
        scheme = urllib.parse.urlsplit(url or '').scheme
    except ValueError:
        return None
    return url if scheme in ('http', 'https') else None


def _optional(stamp: str | None) -> datetime | None:
    return local(stamp) if stamp else None


def find(conn: sqlite3.Connection, city_id: str) -> Meeting | None:
    """The meeting with this city Event_ID, or None if we have no such meeting."""
    row = conn.execute(
        'SELECT m.id, t.title, t.source_url, t.first_seen, m.starts_at, m.missing_since, '
        'f.fetched_at '
        'FROM meetings m JOIN topics t ON t.id = m.id '
        'LEFT JOIN fetches f ON f.topic_id = m.id '
        'WHERE m.city_id = ?', (city_id,)).fetchone()
    if row is None:
        return None
    bills = [BillLink(LinkRole(r['role']), r['number']) for r in conn.execute(
        'SELECT l.role, b.number FROM topic_links l JOIN bills b ON b.id = l.to_id '
        'WHERE l.from_id = ? AND l.role IN (?, ?) '
        'ORDER BY l.ordinal IS NULL, l.ordinal, CAST(b.number AS INTEGER), b.number',
        (row['id'], *BILL_ROLES))]
    # Agenda positions count separately for each role, so show one role's bills
    # together. The sort is stable, so each keeps its place within its role.
    bills.sort(key=lambda bill: BILL_ROLES.index(bill.role))
    # The last change to anything the page says about the meeting. held_by is
    # left out: it is our own matching, not city information.
    changed = conn.execute(
        'SELECT changed_at FROM history WHERE row_id = ? AND ('
        "table_name IN ('topics', 'meetings') OR (table_name = 'topic_links' "
        "AND json_extract(data, '$.role') IN (?, ?))) "
        'ORDER BY id DESC LIMIT 1', (row['id'], *BILL_ROLES)).fetchone()
    starts = _optional(row['starts_at'])
    return Meeting(
        title=row['title'],
        starts=starts,
        all_day=starts is not None and is_date_only(starts),
        missing_from_latest_upstream=row['missing_since'] is not None,
        url=_web_url(row['source_url']),
        bills=bills,
        last_fetched=_optional(row['fetched_at']),
        last_updated=_optional(changed['changed_at'] if changed else None),
        first_seen=local(row['first_seen']),
    )
