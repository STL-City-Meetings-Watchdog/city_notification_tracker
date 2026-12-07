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

"""The City of St. Louis iCal feeds: fetching them and turning events into ``Event``.

The city publishes one feed per *event type* (not per body), at
``iCalGen.cfm?eventType=...``. Each VEVENT looks like::

    UID:STL-55577
    URL:https://www.stlouis-mo.gov/events/eventdetails.cfm?Event_ID=55577
    SUMMARY:CDA Selection Committee
    DTSTART;TZID=America/Chicago:20261005T140000
    ORGANIZER;CN=Doe\\, Jane:MAILTO:jdoe@example.com

Times are city-local. ``Event`` carries them as UTC text in the form the
schema uses, '2026-10-05T19:00:00Z'.
"""

import logging
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import NamedTuple
from zoneinfo import ZoneInfo

from icalendar import Calendar
from icalendar.cal import Component

from shared import http

log = logging.getLogger(__name__)

# external_ids namespace for the city's Event_ID.
SOURCE = 'stlouis-mo.gov:event'

FEED_URL = 'https://www.stlouis-mo.gov/customcf/endpoints/events/iCalGen.cfm?eventType={}'
EVENT_TYPES = [
    'Meeting',
    'Aldermanic Committee Meeting',
    'Aldermanic General Meeting',
    'Aldermanic Special Committee Meeting',
]

CITY_TZ = ZoneInfo('America/Chicago')


@dataclass(frozen=True)
class Event:
    key: str                   # the city's Event_ID; with SOURCE, identifies the meeting
    title: str
    description: str           # used to recognise the body; long, mostly boilerplate
    location: str | None
    starts_at: str | None      # UTC, 'YYYY-MM-DDTHH:MM:SSZ'
    ends_at: str | None
    url: str | None            # the city's page for the event
    contact: str | None        # the organizer, 'Name <address>'


class Feed(NamedTuple):
    events: list[Event]
    skipped: int               # events present in the feed that we could not use


def feed_urls() -> list[str]:
    """The URL of every feed we read."""
    return [FEED_URL.format(urllib.parse.quote(t)) for t in EVENT_TYPES]


def fetch(url: str, timeout: float = 60) -> bytes:
    """GET a feed, through the proxy if stlouis-mo.gov needs one (see shared.http)."""
    request = urllib.request.Request(
        http.fetch_url(url), headers={'User-Agent': http.user_agent()})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def parse_feed(data: bytes) -> Feed:
    """Every usable event in one feed, and how many could not be used.

    An event that cannot be read is logged, counted and skipped. Raises if the
    data is not a whole calendar (a truncated download, say).
    """
    events, skipped = [], 0
    for vevent in Calendar.from_ical(data).walk('VEVENT'):
        try:
            event = parse_event(vevent)
        except Exception:
            log.exception('skipping unreadable event %r', str(vevent.get('uid', '?')))
            skipped += 1
            continue
        if event is None:
            skipped += 1
        else:
            events.append(event)
    return Feed(events, skipped)


def parse_event(vevent: Component) -> Event | None:
    """One VEVENT as an ``Event``; None if it has no title or no usable identifier."""
    uid = str(vevent.get('uid') or '').strip()
    url = str(vevent.get('url') or '').strip() or None
    title = str(vevent.get('summary') or '').strip()
    key = _event_id(url) or uid
    if not title or not key:
        log.warning('skipping event with no %s: uid=%r url=%r',
                    'title' if not title else 'identifier', uid, url)
        return None
    # icalendar drops a property it cannot read instead of raising. Keep the
    # event (the schema allows a meeting with no time) but say what was lost.
    for prop, problem in vevent.errors:
        log.warning('event %s (%r): unreadable %s: %s', key, title, prop, problem)
    return Event(
        key=key,
        title=title,
        description=str(vevent.get('description') or '').strip(),
        location=str(vevent.get('location') or '').strip() or None,
        starts_at=_utc(vevent.decoded('dtstart')) if 'dtstart' in vevent else None,
        ends_at=_utc(vevent.decoded('dtend')) if 'dtend' in vevent else None,
        url=url,
        contact=_contact(vevent.get('organizer')),
    )


def _event_id(url: str | None) -> str | None:
    """The Event_ID query parameter of an event page URL."""
    if not url:
        return None
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    ids = {k.lower(): v for k, v in query.items()}.get('event_id')
    return ids[0].strip() if ids and ids[0].strip() else None


def _utc(value: datetime | date) -> str:
    """A feed date or datetime as UTC text. Anything without a zone is city-local."""
    if not isinstance(value, datetime):  # an all-day event: a date
        value = datetime(value.year, value.month, value.day)
    if value.tzinfo is None:
        value = value.replace(tzinfo=CITY_TZ)
    return value.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _contact(organizer) -> str | None:
    """'Name <address>' from an ORGANIZER property, or whichever half it has."""
    if not organizer:
        return None
    name = str(organizer.params.get('CN') or '').strip()
    address = re.sub(r'^mailto:', '', str(organizer), flags=re.IGNORECASE).strip()
    if name and address:
        return f'{name} <{address}>'
    return name or address or None
