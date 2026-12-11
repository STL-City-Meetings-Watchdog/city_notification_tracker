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

"""Linking meetings to bills, after both have been scraped.

Two kinds of evidence, for two kinds of meeting:

* A meeting still to come: its page on the city's site lists the bills it
  ``hears`` and, in prose, those it ``engrosses``. The page is the authority,
  so links are added, reordered and removed to match it.
* A meeting past: a bill's own timeline says which committee heard it on what
  day. Links are only ever added. The city's pages drop old information, so
  something no longer being said about a past meeting means nothing.

An unmatched reference (a source names something we cannot find or read) is
skipped, logged as an error and tried again on the next pass. It never causes a
link to be removed. The retries end when the meeting starts or, for a past
hearing, when it falls out of the backlink window.
"""

import logging
import re
import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from bs4 import BeautifulSoup

from scraper import bills, bodies
from shared import db, http
from shared.city_time import CITY_TZ
from shared.link_role import LinkRole

log = logging.getLogger(__name__)

# Starts every such log message, so they can be searched for.
UNMATCHED = 'UNMATCHED REFERENCE'

EVENT_URL = 'https://www.stlouis-mo.gov/events/eventdetails.cfm?Event_ID={}'

# "The committee will engross Board Bill Number 109AAIC", or "... engross the
# following Board Bill: Board Bill Number 47". The letters say which version of
# the text; the bill is known by the digits.
ENGROSS = re.compile(r'\bengross(?:es|ed)?\s+(?:the\s+following\s+Board\s+Bill\s*:\s*)?'
                     r'Board\s+Bill\s+(?:Number\s+)?(\d+)[A-Z]*\b', re.IGNORECASE)

# The Board of Aldermen and every body that is part of it. Takes LinkRole.PART_OF.
ALDERMANIC = """
    WITH RECURSIVE aldermanic(id) AS (
        SELECT id FROM bodies WHERE slug = 'aldermen'
        UNION
        SELECT l.from_id FROM topic_links l JOIN aldermanic a ON l.to_id = a.id
         WHERE l.role = ?)
"""


@dataclass(frozen=True)
class Agenda:
    hears: tuple[str, ...]       # BBIds, in the order listed
    engrosses: tuple[str, ...]   # bill numbers, in the order listed
    unreadable: tuple[str, ...] = ()   # what is on the page that we could not read

    @property
    def complete(self) -> bool:
        return not self.unreadable


def parse_agenda(data: bytes) -> Agenda:
    """What a meeting's page says about bills. Raises if it is not such a page."""
    soup = BeautifulSoup(data, 'html.parser')
    if soup.find(id='overview') is None:
        raise ValueError('not an event page: no overview section')

    hears: list[str] = []
    unreadable: list[str] = []
    heading = soup.find('h2', id='bills')
    if heading is not None:
        for node in heading.find_next_siblings():
            if node.name == 'h2':
                break
            for a in node.find_all('a', href=True):
                key = bills.bill_key(a['href'])
                if key:
                    hears.append(key)
                else:
                    unreadable.append(f'a link in its bills section to {a["href"]!r}')
    if heading is not None and not hears and not unreadable:
        unreadable.append('a bills section with no links to bills')

    # Words may be split across tags and joined by non-breaking spaces.
    text = ' '.join(soup.get_text().split())
    engrosses = ENGROSS.findall(text)
    # If it talks of engrossing in words we do not know, say so.
    mentioned = len(re.findall(r'\bengross(?:es|ed)?\b', text, re.IGNORECASE))
    if mentioned != len(engrosses):
        unreadable.append(f'{mentioned - len(engrosses)} mention(s) of engrossing')

    return Agenda(tuple(dict.fromkeys(hears)), tuple(dict.fromkeys(engrosses)),
                  tuple(unreadable))


@dataclass
class LinkSyncReport:
    agendas: int = 0           # meeting pages read
    failed_agendas: int = 0
    added: int = 0
    removed: int = 0
    unresolved: int = 0        # a bill named on a meeting page that we do not have
    no_meeting: int = 0        # a recent hearing with no meeting here to match
    ambiguous: int = 0         # a recent hearing matching more than one meeting


def _have(conn: sqlite3.Connection, meeting_id: int, role: LinkRole) -> dict[int, int | None]:
    return {r['to_id']: r['ordinal'] for r in conn.execute(
        'SELECT to_id, ordinal FROM topic_links WHERE from_id = ? AND role = ?', (meeting_id, role))}


def _add(conn: sqlite3.Connection, meeting_id: int, bill_id: int, role: LinkRole,
         ordinal: int | None) -> None:
    conn.execute(
        'INSERT INTO topic_links (from_id, from_kind, to_id, to_kind, role, ordinal) '
        "VALUES (?, 'meeting', ?, 'bill', ?, ?)", (meeting_id, bill_id, role, ordinal))


def reconcile(conn: sqlite3.Connection, meeting_id: int, role: LinkRole,
              wanted: dict[int, int], remove: bool, result: LinkSyncReport) -> None:
    """Make a meeting's ``role`` links match ``wanted`` (bill id to agenda
    position), writing only what differs.

    With ``remove`` false, links not in ``wanted`` are left alone.
    """
    have = _have(conn, meeting_id, role)
    for bill_id, ordinal in wanted.items():
        if bill_id not in have:
            _add(conn, meeting_id, bill_id, role, ordinal)
            result.added += 1
        elif have[bill_id] != ordinal:
            conn.execute('UPDATE topic_links SET ordinal = ? '
                         'WHERE from_id = ? AND to_id = ? AND role = ?',
                         (ordinal, meeting_id, bill_id, role))
    if remove:
        for bill_id in have.keys() - wanted.keys():
            conn.execute('DELETE FROM topic_links WHERE from_id = ? AND to_id = ? AND role = ?',
                         (meeting_id, bill_id, role))
            result.removed += 1


def sync_upcoming(conn: sqlite3.Connection, fetch: Callable[[str], bytes], now: datetime,
                  result: LinkSyncReport) -> None:
    """Read the page of every aldermanic meeting still to come and match its bills."""
    rows = conn.execute(
        ALDERMANIC + "SELECT DISTINCT m.id, m.city_id FROM meetings m "
        "JOIN topic_links h ON h.from_id = m.id AND h.role = ? "
        "WHERE h.to_id IN (SELECT id FROM aldermanic) "
        "AND m.missing_since IS NULL AND m.starts_at > ? ORDER BY m.id",
        (LinkRole.PART_OF, LinkRole.HELD_BY, now.strftime("%Y-%m-%dT%H:%M:%SZ")),
    ).fetchall()
    # Bill numbers start again each session; the newest we hold is the current one.
    session = conn.execute('SELECT MAX(session) FROM bills').fetchone()[0]

    for row in rows:
        try:
            agenda = parse_agenda(fetch(EVENT_URL.format(row["city_id"])))
        except Exception:
            log.exception("could not read the page of event %s", row["city_id"])
            result.failed_agendas += 1
            continue
        result.agendas += 1
        for item in agenda.unreadable:
            log.error(
                "%s: event %s has %s, which we cannot read; removing no links",
                UNMATCHED,
                row["city_id"],
                item,
            )

        with db.transaction(conn):
            found: dict[LinkRole, dict[int, int]] = {LinkRole.HEARS: {}, LinkRole.ENGROSSES: {}}
            unresolved = []
            for ordinal, bbid in enumerate(agenda.hears, 1):
                bill = conn.execute('SELECT topic_id FROM external_ids WHERE source = ? AND key = ?',
                                    (bills.SOURCE, bbid)).fetchone()
                if bill:
                    found[LinkRole.HEARS][bill['topic_id']] = ordinal
                else:
                    unresolved.append(f'BBId {bbid}')
            for ordinal, number in enumerate(agenda.engrosses, 1):
                bill = conn.execute('SELECT id FROM bills WHERE session = ? AND number = ?',
                                    (session, number)).fetchone()
                if bill:
                    found[LinkRole.ENGROSSES][bill['id']] = ordinal
                else:
                    unresolved.append(f'Board Bill Number {number} of session {session}')
            for name in unresolved:
                log.error(
                    "%s: event %s lists %s, but we have no such bill",
                    UNMATCHED,
                    row["city_id"],
                    name,
                )
            result.unresolved += len(unresolved)
            for role, wanted in found.items():
                reconcile(conn, row['id'], role, wanted,
                          agenda.complete and not unresolved, result)


def sync_past(conn: sqlite3.Connection, matchers: Sequence[bodies.Matcher],
              scraped: Sequence[tuple[int, bills.Bill]], now: datetime, backlink_days: int,
              result: LinkSyncReport) -> None:
    """Link each recent committee hearing to the meeting where it happened.

    The timeline gives a committee and a date, so the meeting is the one that
    committee held on that date. If there is none, or more than one, no link is
    made. Only hearings in the last ``backlink_days`` days are considered.
    """
    today = now.astimezone(CITY_TZ).date()
    since = today - timedelta(days=backlink_days)
    ids = {m.slug: m.id for m in matchers}

    for bill_id, bill in scraped:
        for action in bill.actions:
            if action.step != 'Committee Hearing' or not since <= action.on <= today:
                continue
            held: list[int] = []
            for slug in bodies.classify(matchers, action.committee):
                for row in conn.execute(
                        'SELECT m.id, m.starts_at FROM meetings m '
                        'JOIN topic_links h ON h.from_id = m.id AND h.role = ? '
                        'WHERE h.to_id = ? AND m.missing_since IS NULL AND m.starts_at <= ?',
                        (LinkRole.HELD_BY, ids[slug], now.strftime('%Y-%m-%dT%H:%M:%SZ'))):
                    started = datetime.fromisoformat(row['starts_at']).astimezone(CITY_TZ)
                    if started.date() == action.on:
                        held.append(row['id'])
            if len(held) != 1:
                if held:
                    result.ambiguous += 1
                else:
                    result.no_meeting += 1
                log.error('%s: bill %s (BBId %s) had a hearing of %r on %s, but %s meetings '
                          'match; not linked', UNMATCHED, bill.number, bill.key,
                          action.committee, action.on, len(held))
                continue
            with db.transaction(conn):
                if bill_id not in _have(conn, held[0], LinkRole.HEARS):
                    _add(conn, held[0], bill_id, LinkRole.HEARS, None)
                    result.added += 1


def sync(conn: sqlite3.Connection, matchers: Sequence[bodies.Matcher],
         scraped: Sequence[tuple[int, bills.Bill]], backlink_days: int,
         fetch: Callable[[str], bytes] = http.fetch, now: datetime | None = None) -> LinkSyncReport:
    """Both halves. ``scraped`` is what ``bills.sync`` read this pass."""
    now = now or datetime.now(timezone.utc)
    result = LinkSyncReport()
    sync_upcoming(conn, fetch, now, result)
    sync_past(conn, matchers, scraped, now, backlink_days, result)
    return result
