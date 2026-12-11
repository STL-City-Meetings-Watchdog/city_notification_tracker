# stl-topics

A reimplementation of `../stl-meetings`: follow St. Louis city government and
(eventually) notify subscribers of changes. Everything followable is a "topic":
a meeting, a body (board, committee, agency) or a bill.

## Layout and commands

`app/` is one image running four processes (see `../docker-compose.yml`):

| Package | State |
|---|---|
| `migrator/` | yoyo migrations (`app/migrations/`), then seeds bodies |
| `scraper/` | meetings, then bills, then links, every `SCRAPE_INTERVAL_HOURS` (12) |
| `web/` | summarizes upcoming topics for the public web
| `notifier/` | placeholder; does nothing |

A page names a meeting with `meeting_mention` (`web/templates/mentions.html`),
which links it. Do not write the link in a page.

From `app/` (system Python lacks the dependencies; a pyenv warning about
`.python-version` is harmless):

    uv run python -m unittest discover -s tests -t .
    DATA_DIR=../data uv run python -m migrator

`DATA_DIR` has no default. `../data/topics.db` is gitignored and is often a copy
of a deployed database that the maintainer wants examined: open it read-only.

## Data model

SQLite, class table inheritance: `topics` plus `meetings`, `bodies`, `bills`
sharing its ids. `topic_links` joins them (`held_by`, `hears`, `engrosses`, `part_of`).
Roles are `shared/link_role.py`'s `LinkRole`, never a bare string; adding one also
means widening the CHECK (a test fails until both agree).
`external_ids` maps a source's key (a bill's BBId) to a topic. A meeting carries
the city's Event_ID itself: `meetings.city_id`, required and unique, and the key of
its page, `meetings/<city_id>`.
Timestamps are UTC text, `YYYY-MM-DDTHH:MM:SSZ`; the city is America/Chicago.

`history` is filled by triggers on `topics`, `meetings`, `bills`, `bodies` and
`topic_links`. Read `migrations/0003_history.sql` before touching the schema.

- A change to a tracked table's columns must drop and re-create its triggers
  (see `0004`). `tests/test_history.py` fails until then.
- Rewrite a row freely, but never delete and re-insert unchanged rows: that
  records noise. See `reconcile_held_by`.
- Do not add a column that changes on every pass (such as "last seen"). When a
  meeting was last read is in the untracked `fetches` table for that reason.
- Order history by `id`, not `changed_at`. A key absent from old JSON means NULL.
- yoyo tracks migrations by name. Editing an applied one silently does nothing
  to existing databases. Once anything is in production, only add new ones.

## Changing a constraint (a CHECK, key or foreign key)

SQLite cannot alter these, so a migration rebuilds the table. Done in this order
it records nothing in `history` (tried on a populated database: 0 rows added, all
rows kept, triggers and index back, `PRAGMA foreign_key_check` empty). Example:
widening `topic_links`' role CHECK.

    CREATE TABLE topic_links_new ( ...the full new definition, new CHECK... );
    INSERT INTO topic_links_new (from_id, from_kind, to_id, to_kind, role, ordinal)
    SELECT from_id, from_kind, to_id, to_kind,
           CASE role WHEN 'takes_up' THEN 'hears' ELSE role END,   -- renames go here
           ordinal
    FROM topic_links;
    DROP TABLE topic_links;                       -- takes its triggers and index with it
    ALTER TABLE topic_links_new RENAME TO topic_links;
    CREATE INDEX topic_links_to ON topic_links (to_id, role);
    -- then the table's three history triggers, copied from the latest migration
    -- that defines them (0003 for topic_links), ahead of any edit to them

- Name the columns in the INSERT. The copy is quiet only because the new table
  has no triggers yet, so create them last.
- Do not `ALTER TABLE x RENAME TO x_old` and build the new table beside it. The
  triggers follow the old table and die with it; the new one silently records
  nothing. Nothing in the migration fails; `tests/test_history.py` does.
- Changing rows after the triggers exist (an UPDATE of `role`, say) records
  history. Do that only if the change should count as news, and then after the
  triggers are back; otherwise fold it into the INSERT's SELECT as above.
- After writing it, run it on a populated copy, not just an empty database:
  compare `history` row counts before and after, then insert, update and delete a
  row to see that all three are recorded.

## Bodies

`app/migrator/body_db_seeds.yaml` is the only source of bodies and their title
regexes. Only the seeder reads it; everything else reads the database.

- The seeder fails if the database has a body the file lacks. Never rename a slug.
- Check new patterns against real titles (`../stl-meetings/data/meetings.db`,
  if present, and the live feeds) and extend `REAL_TITLES` in the tests.
- A meeting may have several bodies or none. Both are fine.
- Hearings, task forces and selection committees are left unmatched on purpose.
- There is no "zoning" body; it is a subject, not a body.

## Bills and their meetings

A pass is `scraper/meetings.py`, `bills.py`, then `links.py`. Links come last so
that neither side has to exist before the other is saved.

- Bills are the current session's, keyed by the city's `BBId`. Printed numbers
  start again each session. The timeline on a bill's page is read, not stored.
- Upcoming aldermanic meetings: the event page is the authority. Linked bills are
  `hears`; "will engross Board Bill Number 59CS" in the prose is `engrosses`.
- Past meetings: `hears` only, matched from the committee and date of a timeline
  hearing within `BILL_BACKLINK_DAYS` (60). Add-only; never remove these.
- A failed page, an unknown bill or an unreadable link must never remove a link.
- Page requests are spaced a second apart (`scraper/__main__.py`).

## Outstanding issue: unmatched references

The city says one thing is connected to another and we cannot find or read the
other: a meeting page names a bill we lack or has a bill link we cannot read, or
a bill's timeline has a hearing that matches no meeting, or several. Today these
only log an error starting `UNMATCHED REFERENCE` (`scraper/links.py`). Nothing
stores them and no page shows them.

Wanted: the meeting or bill page says there is a problem. Leaning towards a small
table (who pointed, what they named, first seen), built along with the pages.
Placeholder "Missing Bill" / "Missing Meeting" topics were considered: one link
per pair and no record of what was named.

## The city's feeds

- The Event_ID comes from the event's URL. An event without one is not stored: the
  scraper logs an error and counts it skipped, which also holds back the search for
  missing meetings while it stays in a feed. The feed's UID has always been
  `STL-<Event_ID>` (all 278 events, 2026-12-10); we do not use it, but warn if it
  stops matching.
- Four iCal feeds by event type, at stlouis-mo.gov. The VPS is blocked, so
  deployed scrapers go through a Cloudflare Worker (`PROXY_BASE`).
- Past events stay about 60 days (observed, not documented).
- No `STATUS` field: cancellation is only wording in the title. We pass it on.
- An unknown event type returns a valid, empty calendar.
- An empty feed is believed. A future meeting in no feed gets `missing_since`,
  unless a feed or event failed that pass.
- Timeouts happen. There is deliberately no early retry.

## Not built yet

- Scraping documents, and keeping document versions.
- A page saying why meetings older than the city's feeds are not shown.
- Web pages: `bodies/<slug>`, `bills/<session>/<number>` (then link the bills on
  meeting pages to them), history on meeting pages, and a list of unmatched
  meeting titles. Routes are per kind; there is no generic topic page.
- Notifications and subscriptions. Agreed so far: the notifier walks `history`
  with a saved last-id, and only future meetings are news. Open: whether
  following a body includes its sub-bodies.

Postgres was considered and set aside for simplicity.

`engrosses` links for past meetings: too complex to be worth building.
