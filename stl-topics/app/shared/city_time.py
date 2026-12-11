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

"""St. Louis time. The database keeps UTC text; the city, and the people
reading about it, are in America/Chicago."""

from datetime import datetime, time
from zoneinfo import ZoneInfo

CITY_TZ = ZoneInfo('America/Chicago')


def local(stamp: str) -> datetime:
    """A time from the database, in St. Louis (so ``%Z`` gives CST or CDT)."""
    return datetime.fromisoformat(stamp).astimezone(CITY_TZ)


def is_date_only(starts: datetime) -> bool:
    """The scraper stores a date with no time as local midnight."""
    return starts.time() == time()
