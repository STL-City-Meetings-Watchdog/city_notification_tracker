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

"""Settings read from the environment, shared by every process.

These are functions, not module-level constants, so that importing
``shared`` (in a test, say) never fails just because the environment is bare.
"""

import os


def base_url():
    return os.environ.get('BASE_URL', 'http://localhost:8000')


def proxy_base():
    """Prefix of the Cloudflare Worker proxy, e.g. 'https://host/?url=', or ''.

    stlouis-mo.gov drops connections from our VPS provider's IP range, so
    fetches for that host go through the Worker (see shared.http). Empty (the
    default) means fetch directly, which is what dev and tests want.
    """
    return os.environ.get('PROXY_BASE', '')


def scrape_interval_hours():
    """Hours between scraper runs; SCRAPE_INTERVAL_HOURS, default 12."""
    hours = float(os.environ.get('SCRAPE_INTERVAL_HOURS') or 12)
    if hours <= 0:
        raise RuntimeError(f'SCRAPE_INTERVAL_HOURS must be positive, got {hours}')
    return hours


def bill_backlink_days():
    """How far back a committee hearing may be and still be linked to its meeting.

    BILL_BACKLINK_DAYS, default 60: about as long as the city's feeds keep a
    past meeting, so older hearings have no meeting here to link to.
    """
    days = int(os.environ.get('BILL_BACKLINK_DAYS') or 60)
    if days < 0:
        raise RuntimeError(f'BILL_BACKLINK_DAYS must not be negative, got {days}')
    return days


def db_path():
    """Where topics.db lives, inside DATA_DIR.

    DATA_DIR has no default on purpose: docker-compose.yml sets it next to the
    volume mount, and locally you pass it (mkdir -p data; DATA_DIR=./data
    flask --app web run). A guessed default plus makedirs would turn a missing
    volume into a silently empty database inside the container.
    """
    data_dir = os.environ.get('DATA_DIR')
    if not data_dir:
        raise RuntimeError('DATA_DIR is not set')
    if not os.path.isdir(data_dir):
        raise RuntimeError(f'DATA_DIR {data_dir!r} is not a directory - is the volume mounted?')
    return os.path.join(data_dir, 'topics.db')
