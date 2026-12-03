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

"""Apply pending schema migrations: ``python -m migrator``.

Run it as its own step (the one-shot ``stl-topics-migrator`` compose service)
and start the workers only after it succeeds. It exits non-zero if a
migration fails, which is what keeps the workers from starting.
"""

from migrator import bodies, migrate
from shared import config, db


def main():
    path = config.db_path()
    migrate(path)
    print(f'migrated {path}', flush=True)

    # Then bring the governing bodies in line with body_db_seeds.yaml. Loading first
    # means a typo in that file fails here, before the workers start.
    wanted = bodies.load()
    conn = db.connect(path)
    try:
        bodies.seed(conn, wanted)
    finally:
        conn.close()
    print(f'seeded {len(wanted)} bodies from {bodies.BODIES_FILE.name}', flush=True)


if __name__ == '__main__':
    main()
