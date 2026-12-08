# stl-topics

A reimplementation of `../stl-meetings`: follow St. Louis city government and
(eventually) notify subscribers of changes. Everything followable is a "topic":
a meeting, a body (board, committee, agency) or a bill.

## Layout and commands

`app/` is one image running four processes (see `../docker-compose.yml`):

| Package | State |
|---|---|
| `migrator/` | yoyo migrations (`app/migrations/`), then seeds bodies |
| `scraper/` | iCal feeds into meetings, every `SCRAPE_INTERVAL_HOURS` (12) |
| `web/` | placeholder page showing counts |
| `notifier/` | placeholder; does nothing |

From `app/` (system Python lacks the dependencies; a pyenv warning about
`.python-version` is harmless):

    uv run python -m unittest discover -s tests -t .
    DATA_DIR=../data uv run python -m migrator

`DATA_DIR` has no default. `../data/topics.db` is gitignored and is often a copy
of a deployed database that the maintainer wants examined: open it read-only.

## Data model

SQLite, class table inheritance: `topics` plus `meetings`, `bodies`, `bills`
sharing its ids. `topic_links` joins them (`held_by`, `takes_up`, `part_of`).
`external_ids` maps a source's key (the city's Event_ID) to a topic.
Timestamps are UTC text, `YYYY-MM-DDTHH:MM:SSZ`; the city is America/Chicago.

`history` is filled by triggers on `topics`, `meetings`, `bodies` and
`topic_links`. Read `migrations/0003_history.sql` before touching the schema.

- A change to a tracked table's columns must drop and re-create its triggers
  (see `0004`). `tests/test_history.py` fails until then.
- Rewrite a row freely, but never delete and re-insert unchanged rows: that
  records noise. See `reconcile_held_by`.
- Do not add a column that changes on every pass (such as "last seen").
- Order history by `id`, not `changed_at`. A key absent from old JSON means NULL.
- yoyo tracks migrations by name. Editing an applied one silently does nothing
  to existing databases. Once anything is in production, only add new ones.

## Bodies

`app/migrator/body_db_seeds.yaml` is the only source of bodies and their title
regexes. Only the seeder reads it; everything else reads the database.

- The seeder fails if the database has a body the file lacks. Never rename a slug.
- Check new patterns against real titles (`../stl-meetings/data/meetings.db`,
  if present, and the live feeds) and extend `REAL_TITLES` in the tests.
- A meeting may have several bodies or none. Both are fine.
- Hearings, task forces and selection committees are left unmatched on purpose.
- There is no "zoning" body; it is a subject, not a body.

## The city's feeds

- Four iCal feeds by event type, at stlouis-mo.gov. The VPS is blocked, so
  deployed scrapers go through a Cloudflare Worker (`PROXY_BASE`).
- Past events stay about 60 days (observed, not documented).
- No `STATUS` field: cancellation is only wording in the title. We pass it on.
- An unknown event type returns a valid, empty calendar.
- An empty feed is believed. A future meeting in no feed gets `missing_since`,
  unless a feed or event failed that pass.
- Timeouts happen. There is deliberately no early retry.

## Not built yet

- Scraping documents and bills, and keeping document versions.
- Web pages, including a list of unmatched meeting titles.
- Notifications and subscriptions. Agreed so far: the notifier walks `history`
  with a saved last-id, and only future meetings are news. Open: whether
  following a body includes its sub-bodies.

Postgres was considered and set aside for simplicity.
