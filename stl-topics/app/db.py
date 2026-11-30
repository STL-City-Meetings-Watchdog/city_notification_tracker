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

"""SQLite connection setup, and schema migrations via yoyo-migrations.

Migrations are the files in ``migrations/`` (see https://ollycope.com/software/yoyo/).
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

from yoyo import get_backend, read_migrations

MIGRATIONS_DIR = Path(__file__).parent / 'migrations'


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


def migrate(path, directory=MIGRATIONS_DIR):
    """Apply any migrations the database file at ``path`` has not seen.

    Safe to call on every start and from several processes at once: yoyo holds
    a lock row (``yoyo_lock``) while it works and waits up to 10 seconds for it.
    ``path`` must be a real file; yoyo opens its own connection, so an in-memory
    database would not be shared with ours.
    """
    # sqlite:/// + an absolute path (which begins with a slash) = four slashes.
    with get_backend(f'sqlite:///{Path(path).resolve()}') as backend:
        migrations = read_migrations(str(directory))
        with backend.lock():
            # Work out what to apply *inside* the lock, so a process that
            # waited sees the winner's work and has nothing left to do.
            backend.apply_migrations(backend.to_apply(migrations))


def applied_migrations(conn):
    """Ids of the migrations applied so far, oldest first (read-only)."""
    try:
        rows = conn.execute(
            'SELECT migration_id FROM _yoyo_migration ORDER BY applied_at_utc, rowid'
        ).fetchall()
    except sqlite3.OperationalError:  # yoyo's table does not exist yet
        return []
    return [r[0] for r in rows]
