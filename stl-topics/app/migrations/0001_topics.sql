-- 0001_topics: the Topic supertype and its first subtypes, as Class Table
-- Inheritance (Fowler, PoEAA).
--
--   topics            base table: columns every kind of topic shares
--   meetings/bills/bodies   one extension table per subtype; its PRIMARY KEY is
--                     also a foreign key to topics.id
--   topic_links       typed, directed edges between topics
--   external_ids      how each source system identifies a topic
--
-- Applied by yoyo (see migrator.migrate), which wraps each migration file in its own
-- transaction: do not BEGIN/COMMIT here. Migrations are forward-only.
--
-- SQLite cannot declare "exactly one extension row, and of the right kind", so
-- we approximate it: topics carries UNIQUE (id, kind), and every extension table
-- has its own `kind` column, pinned by a CHECK to its own kind, with a composite
-- foreign key (id, kind) -> topics (id, kind). That makes it impossible for, say,
-- a `bills` row to hang off a topic whose kind is 'meeting'. What it cannot
-- prevent is a topic that has *no* extension row; the app creates the pair in
-- one transaction.
--
-- Timestamps are ISO-8601 UTC text ('2026-11-24T20:53:36Z').
--
-- Adding a subtype later = widen the CHECK on topics.kind (SQLite needs a table
-- rebuild for that) and add its extension table.

-- AUTOINCREMENT so a topic's id is never handed out again after the topic is
-- deleted: the history table (0003) identifies a row by (table_name, row_id),
-- and that has to name one topic for good. The extension tables take their ids
-- from topics, so they need no counter of their own.
CREATE TABLE topics (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL CHECK (kind IN ('meeting', 'bill', 'body')),
    title      TEXT NOT NULL,
    summary    TEXT,
    source_url TEXT,          -- canonical page on the source's own site
    first_seen TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    UNIQUE (id, kind)         -- target for the extension tables' composite FKs
);
CREATE INDEX topics_kind ON topics (kind);

CREATE TABLE meetings (
    id        INTEGER PRIMARY KEY,
    kind      TEXT NOT NULL DEFAULT 'meeting' CHECK (kind = 'meeting'),
    -- The city's Event_ID. Every meeting has one: it names the meeting's page,
    -- and the scraper stores no meeting that lacks it.
    city_id   TEXT NOT NULL UNIQUE,
    starts_at TEXT,           -- some sources publish a meeting before its time
    ends_at   TEXT,
    location  TEXT,
    contact   TEXT,
    FOREIGN KEY (id, kind) REFERENCES topics (id, kind) ON DELETE CASCADE
);
CREATE INDEX meetings_starts_at ON meetings (starts_at);

CREATE TABLE bills (
    id            INTEGER PRIMARY KEY,
    kind          TEXT NOT NULL DEFAULT 'bill' CHECK (kind = 'bill'),
    number        TEXT,       -- as the city prints it
    session       TEXT,       -- legislative session the number belongs to
    sponsors      TEXT,
    introduced_on TEXT,
    status        TEXT,
    FOREIGN KEY (id, kind) REFERENCES topics (id, kind) ON DELETE CASCADE
);

CREATE TABLE bodies (
    id   INTEGER PRIMARY KEY,
    kind TEXT NOT NULL DEFAULT 'body' CHECK (kind = 'body'),
    -- Stable short token for the bodies people subscribe to; the old
    -- stl-meetings "verified_boards" tokens (aldermen, sldc, lcra, ...) go here.
    slug TEXT UNIQUE,
    FOREIGN KEY (id, kind) REFERENCES topics (id, kind) ON DELETE CASCADE
);

-- Directed edges. Reading "from --role--> to":
--   meeting --held_by--> body      which body convened the meeting
--   meeting --hears--> bill        a bill the meeting takes up for a hearing
--   meeting --engrosses--> bill    a bill the meeting is to engross, after the
--                                  full board has perfected it
--   body    --part_of--> body      sub-body to parent body (a tree)
-- The CHECK pins which kinds each role may join, and the composite FKs make
-- from_kind/to_kind agree with the real topics. Cycles among part_of edges are
-- NOT preventable here; code that walks them must cap its depth.
CREATE TABLE topic_links (
    from_id   INTEGER NOT NULL,
    from_kind TEXT NOT NULL,
    to_id     INTEGER NOT NULL,
    to_kind   TEXT NOT NULL,
    role      TEXT NOT NULL,
    ordinal   INTEGER,        -- agenda position, for hears and engrosses
    PRIMARY KEY (from_id, to_id, role),
    FOREIGN KEY (from_id, from_kind) REFERENCES topics (id, kind) ON DELETE CASCADE,
    FOREIGN KEY (to_id, to_kind)     REFERENCES topics (id, kind) ON DELETE CASCADE,
    CHECK (from_id <> to_id),
    CHECK (
           (role = 'held_by'   AND from_kind = 'meeting' AND to_kind = 'body')
        OR (role = 'hears'     AND from_kind = 'meeting' AND to_kind = 'bill')
        OR (role = 'engrosses' AND from_kind = 'meeting' AND to_kind = 'bill')
        OR (role = 'part_of'   AND from_kind = 'body'    AND to_kind = 'body')
    )
);
CREATE INDEX topic_links_to ON topic_links (to_id, role);

-- One row per (source, key) the world uses for a topic. `source` is a namespace
-- that includes the kind of thing, e.g. 'stlouis-mo.gov:bill' (BBId),
-- 'civicclerk:event', 'civicclerk:category'. (A meeting's city Event_ID is a
-- column of its own, meetings.city_id.)
-- A source key identifies at most one topic; a topic may have many keys.
CREATE TABLE external_ids (
    source   TEXT NOT NULL,
    key      TEXT NOT NULL,
    topic_id INTEGER NOT NULL REFERENCES topics (id) ON DELETE CASCADE,
    PRIMARY KEY (source, key)
);
CREATE INDEX external_ids_topic ON external_ids (topic_id);
