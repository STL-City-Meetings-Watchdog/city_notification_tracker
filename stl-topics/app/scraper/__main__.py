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

"""The scraper process: ``python -m scraper``.

Reads the city's iCal feeds every SCRAPE_INTERVAL_HOURS (default 12) and saves
the meetings, each linked to the body that held it.
"""

import logging
import time

from scraper import bodies, meetings
from shared import config, db

log = logging.getLogger('scraper')


def run_once(path):
    """One pass over every feed. Rules are re-read from the database each time."""
    conn = db.connect(path)
    try:
        matchers = bodies.load_matchers(conn)
        if not matchers:
            log.warning('no bodies in the database; every meeting will be unmatched')
        result = meetings.sync(conn, matchers)
    finally:
        conn.close()
    log.info('sync done: %s', result)
    return result


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
    path = config.db_path()
    db.require_current_schema(path)
    seconds = config.scrape_interval_hours() * 3600
    while True:
        try:
            run_once(path)
        except Exception:  # a bad pass must not end the process; try again next time
            log.exception('sync failed')
        time.sleep(seconds)


if __name__ == '__main__':
    main()
