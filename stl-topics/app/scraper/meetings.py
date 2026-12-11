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

"""Writing meetings to the database, and the sync that drives it."""

import logging
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import NamedTuple

from scraper import bodies, ical
from shared import db

log = logging.getLogger(__name__)


class Saved(NamedTuple):
    topic_id: int
    created: bool          # False: it was already there and was brought up to date
    bodies: list[str]      # slugs of the bodies that held it; [] if none matched


def save_meeting(conn: sqlite3.Connection, matchers: Sequence[bodies.Matcher],
                 event: ical.Event) -> Saved:
    """Create the meeting for ``event``, or update it if we have seen it before.

    "Seen before" means a meeting with the same ``city_id``. The
    topic, its meeting row and the ``held_by`` links are written in
    one transaction, so a failure leaves nothing half-made. Only the fields the
    feed supplies are touched; anything else on the topic is left alone. Being
    given an event at all means it is on the calendar, so ``missing_since`` is
    cleared.
    """
    with db.transaction(conn):
        row = conn.execute('SELECT id FROM meetings WHERE city_id = ?',
                           (event.city_id,)).fetchone()
        topic_id: int
        if row is None:
            created = True
            new_id = conn.execute(
                "INSERT INTO topics (kind, title, source_url) VALUES ('meeting', ?, ?)",
                (event.title, event.url)).lastrowid
            assert new_id is not None  # an INSERT always has one
            topic_id = new_id
            conn.execute(
                'INSERT INTO meetings (id, city_id, starts_at, ends_at, location, contact) '
                'VALUES (?, ?, ?, ?, ?, ?)',
                (topic_id, event.city_id, event.starts_at, event.ends_at, event.location,
                 event.contact))
        else:
            created = False
            topic_id = row['id']
            conn.execute('UPDATE topics SET title = ?, source_url = ? WHERE id = ?',
                         (event.title, event.url, topic_id))
            conn.execute(
                'UPDATE meetings SET starts_at = ?, ends_at = ?, location = ?, contact = ?, '
                'missing_since = NULL WHERE id = ?',
                (event.starts_at, event.ends_at, event.location, event.contact, topic_id))
        slugs = bodies.reconcile_held_by(conn, matchers, topic_id, event.title, event.description)
        conn.execute(
            "INSERT INTO fetches (topic_id, fetched_at) "
            "VALUES (?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) "
            'ON CONFLICT (topic_id) DO UPDATE SET fetched_at = excluded.fetched_at', (topic_id,))
    return Saved(topic_id, created, slugs)


@dataclass
class MeetingSyncReport:
    created: int = 0
    updated: int = 0
    unmatched: int = 0         # saved, but no body recognised them
    failed_feeds: int = 0
    failed_events: int = 0     # parsed, but could not be saved
    skipped_events: int = 0    # in a feed, but could not be parsed
    newly_missing: int = 0     # future meetings found to have left every feed


def mark_missing(conn: sqlite3.Connection, seen: set[str], now: str) -> int:
    """Set ``missing_since`` on future meetings whose event is not in ``seen``.

    ``seen`` must hold the city ID of every event in every feed, or meetings that
    are still there will be flagged. Only meetings starting after ``now`` are
    considered: the city drops past events from its feeds after a while (about
    60 days, as observed), so a past meeting's absence means nothing. One
    already flagged keeps its original time. Returns how many were flagged.
    """
    with db.transaction(conn):
        rows = conn.execute(
            'SELECT m.id, m.city_id, t.title FROM meetings m '
            'JOIN topics t ON t.id = m.id '
            'WHERE m.missing_since IS NULL AND m.starts_at > ?', (now,)).fetchall()
        present = {row['id'] for row in rows if row['city_id'] in seen}
        gone = {row['id']: row for row in rows if row['id'] not in present}
        for row in gone.values():
            conn.execute('UPDATE meetings SET missing_since = ? WHERE id = ?', (now, row['id']))
            log.info('meeting no longer in any feed: %r (event %s)', row['title'], row['city_id'])
    return len(gone)


def sync(conn: sqlite3.Connection, matchers: Sequence[bodies.Matcher],
         fetch: Callable[[str], bytes] = ical.fetch,
         urls: Sequence[str] | None = None,
         now: str | None = None) -> MeetingSyncReport:
    """Read every feed, save every meeting in it, and flag those that have gone.

    A feed that cannot be fetched or parsed, or a meeting that cannot be saved,
    is logged and counted and does not stop the rest. The same meeting can
    appear in more than one feed; it is saved once per run.

    Missing meetings are looked for (see ``mark_missing``) only after a clean
    pass - every feed read, every event parsed and saved. Otherwise an absence
    may be our failure, not the city's doing. A feed that is read successfully
    and holds nothing is taken at its word: its meetings are gone.
    ``now`` is UTC text, defaulting to the present.
    """
    result = MeetingSyncReport()
    seen: set[str] = set()
    for url in urls if urls is not None else ical.feed_urls():
        try:
            events, skipped = ical.parse_feed(fetch(url))
        except Exception:
            log.exception('could not read feed %s', url)
            result.failed_feeds += 1
            continue
        result.skipped_events += skipped
        log.info('%d events in %s', len(events), url.rsplit('=', 1)[-1])
        for event in events:
            if event.city_id in seen:
                continue
            seen.add(event.city_id)
            try:
                saved = save_meeting(conn, matchers, event)
            except Exception:
                log.exception('could not save event %s (%r)', event.city_id, event.title)
                result.failed_events += 1
                continue
            if saved.created:
                result.created += 1
            else:
                result.updated += 1
            if not saved.bodies:
                result.unmatched += 1
                if saved.created:  # most boards are untracked; say so once, when first seen
                    log.info('new meeting with no body: %r', event.title)
    if result.failed_feeds or result.failed_events or result.skipped_events:
        log.warning('not looking for missing meetings: the pass was not clean (%d feeds failed, '
                    '%d events skipped, %d not saved)', result.failed_feeds,
                    result.skipped_events, result.failed_events)
    else:
        result.newly_missing = mark_missing(
            conn, seen, now or datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
    return result
