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

Every SCRAPE_INTERVAL_HOURS (default 12), in three steps: meetings from the
city's iCal feeds, each linked to the body that held it; board bills from the
city's pages; then the links between the two, which needs both.
"""

import logging
import time

from scraper import bills, bodies, links, meetings
from shared import config, db, http

log = logging.getLogger('scraper')


# Seconds to wait before each page request, to go easy on the city's site.
PAUSE = 1.0


def fetch_page(url):
    time.sleep(PAUSE)
    return http.fetch(url)


def step(name, run):
    """Run one step of a pass. A failure is logged and does not stop the others."""
    try:
        result = run()
    except Exception:
        log.exception('%s failed', name)
        return None
    log.info('%s done: %s', name, result)
    return result


def run_once(path):
    """One pass. Rules are re-read from the database each time.

    Bills are linked to meetings last, so that neither has to be there before
    the other is saved.
    """
    conn = db.connect(path)
    try:
        matchers = bodies.load_matchers(conn)
        if not matchers:
            log.warning('no bodies in the database; every meeting will be unmatched')
        step('meetings', lambda: meetings.sync(conn, matchers))
        scraped = step('bills', lambda: bills.sync(conn, fetch_page))
        step('links', lambda: links.sync(
            conn, matchers, scraped.bills if scraped else [], config.bill_backlink_days(),
            fetch_page))
    finally:
        conn.close()


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
    path = config.db_path()
    db.require_current_schema(path)
    seconds = config.scrape_interval_hours() * 3600
    config.bill_backlink_days()  # a bad value should stop us now, not at step three
    while True:
        try:
            run_once(path)
        except Exception:  # a bad pass must not end the process; try again next time
            log.exception('sync failed')
        time.sleep(seconds)


if __name__ == '__main__':
    main()
