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
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import NamedTuple

from icalendar import Calendar
from icalendar.cal import Component

from shared import http
from shared.city_time import CITY_TZ

log = logging.getLogger(__name__)

FEED_URL = 'https://www.stlouis-mo.gov/customcf/endpoints/events/iCalGen.cfm?eventType={}'
EVENT_TYPES = [
    'Meeting',
    'Aldermanic Committee Meeting',
    'Aldermanic General Meeting',
    'Aldermanic Special Committee Meeting',
]


@dataclass(frozen=True)
class Event:
    city_id: str               # the city's Event_ID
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
    return http.fetch(url, timeout)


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
    """One VEVENT as an ``Event``; None if it has no title or no Event_ID.

    The Event_ID is in the URL. Without it we cannot name the meeting's page or
    know the meeting again, so the event is not used (the caller counts it as
    skipped, which also holds back the search for missing meetings).
    """
    url = str(vevent.get('url') or '').strip() or None
    title = str(vevent.get('summary') or '').strip()
    city_id = _event_id(url)
    uid = str(vevent.get('uid') or '').strip()
    if not title:
        log.warning('skipping event with no title: uid=%r url=%r', uid, url)
        return None
    if city_id is None:
        log.error('skipping %r: no Event_ID in its URL %r (uid %r). It is not stored, and '
                  'missing meetings are not looked for while it stays in the feed',
                  title, url, uid)
        return None
    # The feed's UID has always been 'STL-' and the Event_ID. We do not use it,
    # but if that stops being true something has changed that we should hear of.
    if uid != f'STL-{city_id}':
        log.warning('event %s (%r): its UID %r does not match its Event_ID', city_id, title, uid)
    # icalendar drops a property it cannot read instead of raising. Keep the
    # event (the schema allows a meeting with no time) but say what was lost.
    for prop, problem in vevent.errors:
        log.warning('event %s (%r): unreadable %s: %s', city_id, title, prop, problem)
    return Event(
        city_id=city_id,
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
