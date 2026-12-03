-- depends: 0001_topics
-- 0002_body_matchers: how to recognise a body's meetings.
--
-- One row per regular expression. A body has many; each belongs to one body.
--   field = 'title'        matched against a meeting's title
--           'description'  matched against its description
--           'exclude'      a title matching one of these never matches the body
-- Patterns are case-insensitive and searched for, not anchored (the scraper
-- compiles them with re.IGNORECASE).
--
-- The rows are owned by body_db_seeds.yaml: the migrator's seed step replaces a body's
-- rows with whatever the file says. The scraper reads them from here.

CREATE TABLE body_matchers (
    body_id INTEGER NOT NULL REFERENCES bodies (id) ON DELETE CASCADE,
    field   TEXT NOT NULL CHECK (field IN ('title', 'description', 'exclude')),
    pattern TEXT NOT NULL,
    PRIMARY KEY (body_id, field, pattern)
);
