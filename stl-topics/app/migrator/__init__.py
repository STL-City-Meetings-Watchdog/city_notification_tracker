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

"""Applies schema migrations. Run it with ``python -m migrator``."""

from pathlib import Path

from yoyo import get_backend, read_migrations

from shared import db


def migrate(path, directory=db.MIGRATIONS_DIR):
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
