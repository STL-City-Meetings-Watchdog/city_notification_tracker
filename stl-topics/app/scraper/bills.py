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

"""Board bills: reading the city's pages and saving what they say.

The index lists every bill of the current session; each has a detail page with
its sponsors, dates and a "Legislative History" timeline. The bill's key is the
city's ``BBId``: the printed number starts again each session.

The timeline is not stored. It is handed to ``scraper.links``, which uses the
committee hearings in it to find past meetings.
"""

import logging
import re
import sqlite3
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime

from bs4 import BeautifulSoup, Tag

from shared import db, http

log = logging.getLogger(__name__)

# external_ids namespace for the city's BBId.
SOURCE = "stlouis-mo.gov:bill"

BASE = "https://www.stlouis-mo.gov/government/city-laws/board-bills/"
INDEX_URL = BASE + "index.cfm"
DETAIL_URL = BASE + "boardbill.cfm?bbDetail=true&BBId={}"


@dataclass(frozen=True)
class Action:
    """One entry in a bill's timeline."""

    on: date
    step: str  # 'Committee Hearing', 'Perfection', ...
    committee: str | None  # as the city names it, where the entry links one


@dataclass(frozen=True)
class Bill:
    key: str  # BBId; with SOURCE, identifies the bill
    number: str
    session: str  # '2026-2027'
    title: str
    summary: str | None
    sponsors: str | None  # primary first, then co-sponsors
    introduced_on: str | None  # 'YYYY-MM-DD'
    status: str | None  # the city's "Latest Activity"
    url: str
    actions: tuple[Action, ...] = ()


def bill_key(href: str) -> str | None:
    """The BBId of a link to a board bill; None if it is some other link."""
    parts = urllib.parse.urlsplit(href)
    if not parts.path.endswith("boardbill.cfm"):
        return None
    query = {k.lower(): v for k, v in urllib.parse.parse_qs(parts.query).items()}
    return query["bbid"][0] if "bbid" in query else None


def _text(node: Tag | None) -> str:
    return " ".join(node.get_text(" ").split()) if node else ""


def _date(text: str) -> date | None:
    found = re.search(r"\d\d/\d\d/\d{4}", text)
    return datetime.strptime(found[0], "%m/%d/%Y").date() if found else None


def parse_index(data: bytes) -> list[str]:
    """The BBId of every bill listed. Raises if this is not the index page.

    An empty list is possible: a session with no bills yet.
    """
    table = BeautifulSoup(data, "html.parser").find("table", class_="dataTable")
    if table is None:
        raise ValueError("no table of bills in the index page")
    keys = (bill_key(a["href"]) for a in table.find_all("a", href=True))
    return list(dict.fromkeys(k for k in keys if k))


def parse_bill(data: bytes, key: str) -> Bill:
    """One bill's detail page. Raises if the page is not what we expect."""
    soup = BeautifulSoup(data, "html.parser")
    heading = _text(soup.find("h1"))
    named = re.match(r"Board Bill Number (\S+) In Session (\d{4}-\d{4})", heading)
    if not named:
        raise ValueError(f"bill {key}: unexpected heading {heading!r}")
    number, session = named.groups()

    overview = soup.find("h2", string=re.compile(r"^\s*Overview\s*$"))
    if overview is None:
        raise ValueError(f"bill {key}: no Overview section")
    row = overview.find_next_sibling("div")
    fields = {}
    for label in row.find_all("strong"):
        name = _text(label).rstrip(" :")
        fields[name] = _text(label.parent).removeprefix(_text(label)).strip()
    sponsors = [
        _text(a)
        for a in row.find_all("a", href=True)
        if "representation/profile.cfm" in a["href"]
    ]

    summary = soup.find("h2", string=re.compile(r"^\s*Summary\s*$"))
    introduced = _date(fields.get("Introduced", ""))

    actions = []
    for item in soup.find_all("li", id=re.compile(r"^timeline-")):
        on = _date(_text(item.find(class_="timeline-date")))
        step = _text(item.find(class_="timeline-title"))
        if on is None or not step:
            log.warning("bill %s: unreadable timeline entry %r", key, _text(item)[:100])
            continue
        committee = item.find("a", href=re.compile(r"committee\.cfm"))
        actions.append(Action(on, step, _text(committee) or None))

    return Bill(
        key=key,
        number=number,
        session=session,
        title=_text(soup.find("p", class_="page-summary")) or f"Board Bill {number}",
        summary=(_text(summary.parent.find("p")) or None) if summary else None,
        sponsors=", ".join(sponsors) or None,
        introduced_on=introduced.isoformat() if introduced else None,
        status=fields.get("Latest Activity") or None,
        url=DETAIL_URL.format(key),
        actions=tuple(actions),
    )


def save_bill(conn: sqlite3.Connection, bill: Bill) -> tuple[int, bool]:
    """Create or update the bill; returns (topic id, whether it was created)."""
    with db.transaction(conn):
        found = conn.execute(
            "SELECT topic_id FROM external_ids WHERE source = ? AND key = ?",
            (SOURCE, bill.key),
        ).fetchone()
        values = (
            bill.number,
            bill.session,
            bill.sponsors,
            bill.introduced_on,
            bill.status,
        )
        if found is None:
            topic_id = conn.execute(
                "INSERT INTO topics (kind, title, summary, source_url) VALUES ('bill', ?, ?, ?)",
                (bill.title, bill.summary, bill.url),
            ).lastrowid
            assert topic_id is not None  # an INSERT always has one
            conn.execute(
                "INSERT INTO bills (number, session, sponsors, introduced_on, status, id) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (*values, topic_id),
            )
            conn.execute(
                "INSERT INTO external_ids (source, key, topic_id) VALUES (?, ?, ?)",
                (SOURCE, bill.key, topic_id),
            )
        else:
            topic_id = found["topic_id"]
            conn.execute(
                "UPDATE topics SET title = ?, summary = ?, source_url = ? WHERE id = ?",
                (bill.title, bill.summary, bill.url, topic_id),
            )
            conn.execute(
                "UPDATE bills SET number = ?, session = ?, sponsors = ?, "
                "introduced_on = ?, status = ? WHERE id = ?",
                (*values, topic_id),
            )
    return topic_id, found is None


@dataclass
class BillSyncOutcome:
    created: int = 0
    updated: int = 0
    failed: int = 0  # a bill page that could not be fetched, read or saved
    bills: list[tuple[int, Bill]] = field(
        default_factory=list, repr=False
    )  # (topic id, bill)


def sync(
    conn: sqlite3.Connection, fetch: Callable[[str], bytes] = http.fetch
) -> BillSyncOutcome:
    """Read the index, then save every bill listed.

    A bill that fails is logged and counted and does not stop the rest. A
    failure to read the index raises.
    """
    result = BillSyncOutcome()
    for key in parse_index(fetch(INDEX_URL)):
        try:
            bill = parse_bill(fetch(DETAIL_URL.format(key)), key)
            topic_id, created = save_bill(conn, bill)
        except Exception:
            log.exception("could not read or save bill %s", key)
            result.failed += 1
            continue
        result.bills.append((topic_id, bill))
        if created:
            result.created += 1
        else:
            result.updated += 1
    return result
