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

"""Seeds the database from ``body_db_seeds.yaml``.

The migrator is the only process that reads that file. It validates it
(``load``) and then makes the database agree with it (``seed``): the bodies,
their ``part_of`` hierarchy, and the ``body_matchers`` rows. Everything else
gets body information from the database.
"""

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from shared import db
from shared.link_role import LinkRole

BODIES_FILE = Path(__file__).resolve().parent / 'body_db_seeds.yaml'

_FIELDS = {'slug', 'title', 'parent', 'match', 'description_match', 'exclude'}
_SLUG = re.compile(r'[a-z0-9_]+')


@dataclass(frozen=True)
class Body:
    slug: str
    title: str
    parent: str | None
    match: tuple           # regex source strings, validated but not compiled
    description_match: tuple
    exclude: tuple


def load(path=BODIES_FILE):
    """Read the file into a list of ``Body``; ValueError says what is wrong with it."""
    with open(path, encoding='utf-8') as f:
        doc = yaml.safe_load(f)
    if not isinstance(doc, dict) or not isinstance(doc.get('bodies'), list):
        raise ValueError(f'{path}: expected a top-level "bodies:" list')

    bodies = [_parse(entry, i) for i, entry in enumerate(doc['bodies'], 1)]

    by_slug = {}
    for b in bodies:
        if b.slug in by_slug:
            raise ValueError(f'duplicate slug {b.slug!r}')
        by_slug[b.slug] = b
    for b in bodies:
        if b.parent is not None and b.parent not in by_slug:
            raise ValueError(f'{b.slug}: parent {b.parent!r} is not a body in this file')
        seen, p = {b.slug}, b.parent
        while p is not None:
            if p in seen:
                raise ValueError(f'{b.slug}: parent chain loops back on itself')
            seen.add(p)
            p = by_slug[p].parent
    return bodies


def _parse(entry, n):
    if not isinstance(entry, dict):
        raise ValueError(f'bodies entry {n}: expected a mapping')
    unknown = set(entry) - _FIELDS
    if unknown:  # catches typos like "matches:" that would silently match nothing
        raise ValueError(f'bodies entry {n}: unknown field(s) {sorted(unknown)}')
    slug, title = entry.get('slug'), entry.get('title')
    if not isinstance(slug, str) or not _SLUG.fullmatch(slug):
        raise ValueError(f'bodies entry {n}: slug must be lowercase letters, digits and _, got {slug!r}')
    if not isinstance(title, str) or not title.strip():
        raise ValueError(f'{slug}: title is required')
    parent = entry.get('parent')
    if parent is not None and not isinstance(parent, str):
        raise ValueError(f'{slug}: parent must be a slug')
    return Body(slug, title, parent,
                _patterns(slug, entry, 'match'),
                _patterns(slug, entry, 'description_match'),
                _patterns(slug, entry, 'exclude'))


def _patterns(slug, entry, field):
    raw = entry.get(field) or []
    if not isinstance(raw, list) or not all(isinstance(p, str) for p in raw):
        raise ValueError(f'{slug}: {field} must be a list of strings')
    for p in raw:  # the scraper compiles these later; refuse any it could not
        try:
            re.compile(p, re.IGNORECASE)
        except re.error as e:
            raise ValueError(f'{slug}: bad pattern in {field}: {e}') from e
    return tuple(dict.fromkeys(raw))  # drop repeats, keep order


def seed(conn, bodies):
    """Make the database's bodies agree with ``bodies``; returns {slug: topic id}.

    Keyed on slug. Creates what is missing; for what exists, sets only the
    fields the file owns: title, the ``part_of`` link to the parent, and the
    body's ``body_matchers`` rows (replaced wholesale). Summary, source_url and
    everything else are left alone. Safe to run repeatedly.

    Bodies are meant to be created only from the file, so a body in the
    database that the file does not name is drift - most likely a typo'd or
    renamed slug, which would otherwise quietly create a second body. That
    raises RuntimeError, and because the check runs inside the transaction,
    nothing from this call is kept.
    """
    with db.transaction(conn):
        ids = {}
        for b in bodies:
            row = conn.execute('SELECT id FROM bodies WHERE slug = ?', (b.slug,)).fetchone()
            if row is None:
                tid = conn.execute(
                    "INSERT INTO topics (kind, title) VALUES ('body', ?)", (b.title,)
                ).lastrowid
                conn.execute('INSERT INTO bodies (id, slug) VALUES (?, ?)', (tid, b.slug))
            else:
                tid = row['id']
                conn.execute('UPDATE topics SET title = ? WHERE id = ? AND title <> ?',
                             (b.title, tid, b.title))
            ids[b.slug] = tid
            conn.execute('DELETE FROM body_matchers WHERE body_id = ?', (tid,))
            for field, patterns in (('title', b.match),
                                    ('description', b.description_match),
                                    ('exclude', b.exclude)):
                for pattern in patterns:
                    conn.execute(
                        'INSERT INTO body_matchers (body_id, field, pattern) VALUES (?, ?, ?)',
                        (tid, field, pattern))
        # Second pass, so every parent exists whatever order the file lists them in.
        for b in bodies:
            parent = ids.get(b.parent)  # None when there is no parent
            conn.execute("DELETE FROM topic_links "
                         "WHERE role = ? AND from_id = ? AND to_id IS NOT ?",
                         (LinkRole.PART_OF, ids[b.slug], parent))
            if parent is not None:
                conn.execute(
                    "INSERT OR IGNORE INTO topic_links (from_id, from_kind, to_id, to_kind, role) "
                    "VALUES (?, 'body', ?, 'body', ?)", (ids[b.slug], parent, LinkRole.PART_OF))
        # Last, so the raise below rolls back the inserts and updates above.
        stray = [r for r in conn.execute(
            'SELECT b.slug, t.title FROM bodies b JOIN topics t ON t.id = b.id ORDER BY b.id')
            if r['slug'] not in ids]
        if stray:
            listed = ', '.join(f'{r["slug"]!r} ({r["title"]})' for r in stray)
            raise RuntimeError(
                f'the database has bodies that body_db_seeds.yaml does not: {listed}. '
                'Nothing was changed. If a slug was mistyped or renamed in the file, '
                'put it back; if the body is really gone, delete it from the database '
                'deliberately.')
    return ids
