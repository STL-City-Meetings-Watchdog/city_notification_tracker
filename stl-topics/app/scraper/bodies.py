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

"""Decides which bodies held a meeting, using the rules in the database.

The iCal feeds are split by event type, not by body, and their sponsor field is
always empty, so the body has to be inferred from the meeting's text. The
rules live in the ``body_matchers`` table (put there by the migrator from
``body_db_seeds.yaml``); this module never reads that file.

Meetings that match no body are kept, with no ``held_by`` link. Most of the
city's boards are not ones we track, so this is normal, not an error.
"""

import logging
import re
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass

from shared.link_role import LinkRole

log = logging.getLogger(__name__)

Patterns = tuple[re.Pattern[str], ...]


@dataclass(frozen=True)
class Matcher:
    id: int                # the body's topics.id
    slug: str
    parent: str | None     # slug of the body this is part of
    match: Patterns        # searched in the title
    description_match: Patterns
    exclude: Patterns


def load_matchers(conn: sqlite3.Connection) -> list[Matcher]:
    """Every body's matching rules, read fresh from the database."""
    parents = {r['child']: r['parent'] for r in conn.execute(
        "SELECT c.slug AS child, p.slug AS parent FROM topic_links l "
        "JOIN bodies c ON c.id = l.from_id JOIN bodies p ON p.id = l.to_id "
        "WHERE l.role = ?", (LinkRole.PART_OF,))}
    rules: dict[str, dict[str, list[re.Pattern[str]]]] = {}
    for r in conn.execute(
            'SELECT b.slug, m.field, m.pattern FROM body_matchers m '
            'JOIN bodies b ON b.id = m.body_id ORDER BY b.slug, m.field, m.pattern'):
        try:
            compiled = re.compile(r['pattern'], re.IGNORECASE)
        except re.error as e:
            raise RuntimeError(f'body {r["slug"]!r} has a bad {r["field"]} pattern '
                               f'{r["pattern"]!r}: {e}') from e
        rules.setdefault(r['slug'], {'title': [], 'description': [], 'exclude': []})[r['field']].append(compiled)

    out: list[Matcher] = []
    for r in conn.execute('SELECT id, slug FROM bodies ORDER BY slug'):
        mine = rules.get(r['slug'], {})
        out.append(Matcher(
            r['id'], r['slug'], parents.get(r['slug']),
            *(tuple(mine.get(field, ())) for field in ('title', 'description', 'exclude'))))
    return out


def classify(matchers: Sequence[Matcher], title: str | None,
             description: str | None = '') -> list[str]:
    """Slugs of the bodies a meeting belongs to, most specific only; [] if none."""
    title, description = title or '', description or ''
    hits = [
        m.slug for m in matchers
        if not any(p.search(title) for p in m.exclude)
        and (any(p.search(title) for p in m.match)
             or any(p.search(description) for p in m.description_match))
    ]
    # If a meeting matches a body and one of its ancestors, keep only the body.
    by_slug = {m.slug: m for m in matchers}
    ancestors: set[str] = set()
    for slug in hits:
        seen, p = {slug}, by_slug[slug].parent
        while p is not None and p not in seen:  # the DB cannot forbid a cycle; do not loop
            ancestors.add(p)
            seen.add(p)
            p = by_slug[p].parent if p in by_slug else None
    return [s for s in hits if s not in ancestors]


def reconcile_held_by(conn: sqlite3.Connection, matchers: Sequence[Matcher], meeting_id: int,
                      title: str | None, description: str | None = '') -> list[str]:
    """Make a meeting's ``held_by`` links match its text; returns the slugs.

    Only the difference is written: a link that is already right is left alone,
    a link to a body that no longer matches is deleted, and a new match is
    inserted. A re-scrape that changes nothing writes nothing, which matters
    because changes to ``topic_links`` are recorded in ``history``. A changed
    title can still move a meeting from one body to another.

    An empty result means nothing matched: the meeting has no link. That is the
    normal case for most of the city's boards, so it is not logged above debug;
    the caller decides what is worth saying.

    Does not open a transaction; call it inside the one that saves the meeting.
    """
    slugs = classify(matchers, title, description)
    if not slugs:
        log.debug('no body matches meeting %s: %r', meeting_id, title)
    ids = {m.slug: m.id for m in matchers}
    wanted = {ids[s] for s in slugs}
    have = {row[0] for row in conn.execute(
        "SELECT to_id FROM topic_links WHERE role = ? AND from_id = ?",
        (LinkRole.HELD_BY, meeting_id))}
    for body_id in have - wanted:
        conn.execute("DELETE FROM topic_links WHERE role = ? AND from_id = ? AND to_id = ?",
                     (LinkRole.HELD_BY, meeting_id, body_id))
    for body_id in wanted - have:
        conn.execute(
            "INSERT INTO topic_links (from_id, from_kind, to_id, to_kind, role) "
            "VALUES (?, 'meeting', ?, 'body', ?)", (meeting_id, body_id, LinkRole.HELD_BY))
    return slugs
