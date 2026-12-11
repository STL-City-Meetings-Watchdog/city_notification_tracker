-- depends: 0004_missing_since
-- 0005_fetches: when we last read each topic from its source, for the pages to
-- show.
--
-- This changes on every scraper pass, so it is deliberately NOT a column of a
-- tracked table and has no history triggers: it would bury real changes. A
-- topic with no row has not been read since this table was added.

CREATE TABLE fetches (
    topic_id   INTEGER PRIMARY KEY REFERENCES topics (id) ON DELETE CASCADE,
    fetched_at TEXT NOT NULL    -- UTC, 'YYYY-MM-DDTHH:MM:SSZ'
);
