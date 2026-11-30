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

"""SQLite connection setup, and read-only schema checks.

Applying migrations is the ``migrator`` process's job, not this module's. Migrations
are the files in ``migrations/`` (see https://ollycope.com/software/yoyo/).
yoyo orders them by their ``-- depends:`` comments, falling back to filename
order, and records what it has applied in its own ``_yoyo_*`` tables. Name them
``NNNN_description.sql`` and give each one after the first a
``-- depends: <previous id>`` line, e.g. ``-- depends: 0001_topics``.

Application connections are in autocommit mode: nothing is in a transaction
unless you open one with ``transaction()``. Writers should always use it, since
it takes the write lock up front (BEGIN IMMEDIATE) instead of discovering a
conflict halfway through.
"""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

from yoyo import read_migrations

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / 'migrations'


def connect(path):
    """Open a connection with the settings every user of this DB needs."""
    conn = sqlite3.connect(str(path), autocommit=True)
    conn.row_factory = sqlite3.Row
    # SQLite ignores foreign keys unless asked, per connection.
    conn.execute('PRAGMA foreign_keys = ON')
    conn.execute('PRAGMA journal_mode = WAL')
    conn.execute('PRAGMA busy_timeout = 5000')
    return conn


@contextmanager
def transaction(conn):
    """BEGIN IMMEDIATE ... COMMIT, or ROLLBACK if the block raises."""
    conn.execute('BEGIN IMMEDIATE')
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:
            conn.execute('ROLLBACK')
        raise
    conn.execute('COMMIT')


def applied_migrations(conn):
    """Ids of the migrations applied so far, oldest first (read-only)."""
    try:
        rows = conn.execute(
            'SELECT migration_id FROM _yoyo_migration ORDER BY applied_at_utc, rowid'
        ).fetchall()
    except sqlite3.OperationalError:  # yoyo's table does not exist yet
        return []
    return [r[0] for r in rows]


def require_current_schema(path, directory=MIGRATIONS_DIR):
    """Raise RuntimeError unless every migration file has been applied.

    Workers (web, scraper, notifier) call this at startup instead of migrating
    themselves: ``python -m migrator`` is the one place that changes the
    schema, and it runs to completion before any worker starts.
    """
    conn = connect(path)
    try:
        applied = set(applied_migrations(conn))
    finally:
        conn.close()
    wanted = {m.id for m in read_migrations(str(directory))}
    missing = sorted(wanted - applied)
    if missing:
        raise RuntimeError(
            f'database {str(path)!r} is missing migrations {missing}; '
            'run "python -m migrator" first')
