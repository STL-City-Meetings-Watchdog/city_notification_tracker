-- depends: 0002_body_matchers
-- 0003_history: a record of every change to a topic, kept by triggers.
--
-- One append-only table. Each row says that something happened to one row of
-- one table: it was inserted (I), updated (U) or deleted (D), and what the row
-- held afterwards (for a delete, what it held when it went). `data` is the
-- whole row as JSON, keyed by column name.
--
--   id          orders the changes; a reader keeps "the last id I processed"
--               and asks for anything larger. AUTOINCREMENT so an id is never
--               reused, even after the newest row is deleted.
--   table_name  which table the row belongs to
--   row_id      the row's id; for topic_links, the id of the topic it leaves
--               (from_id), because a link has no id of its own. Topic ids are
--               never reused (topics.id is AUTOINCREMENT), so (table_name,
--               row_id) names one row for good, even after it is deleted.
--   changed_at  when we recorded it, UTC; not when the city made the change
--
-- A version of a row lasts from its changed_at until the next row for the same
-- (table_name, row_id). The latest row is the current state.
--
-- Tracked: topics, meetings, bills, bodies and topic_links. Not tracked: body_matchers
-- (owned by body_db_seeds.yaml, which git already versions) and external_ids.
--
-- An UPDATE that changes no column records nothing, so code may rewrite a row
-- with the values it already has. The triggers name every column explicitly;
-- a migration that adds, drops or renames a column of a tracked table must
-- drop and re-create that table's three triggers, and tests/test_history.py
-- fails until it does. They are written out rather than generated so this
-- file stays a fixed record of what the database does.
--
-- The history lives in the same transaction as the change it records, so a
-- rolled-back change leaves no trace.

CREATE TABLE history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    table_name TEXT NOT NULL,
    row_id     INTEGER NOT NULL,
    op         TEXT NOT NULL CHECK (op IN ('I', 'U', 'D')),
    changed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    data       TEXT NOT NULL CHECK (json_valid(data))
);
CREATE INDEX history_row ON history (table_name, row_id, id);

-- topics

CREATE TRIGGER history_topics_insert AFTER INSERT ON topics
BEGIN
    INSERT INTO history (table_name, row_id, op, data)
    VALUES ('topics', NEW.id, 'I',
        json_object(
            'id', NEW.id,
            'kind', NEW.kind,
            'title', NEW.title,
            'summary', NEW.summary,
            'source_url', NEW.source_url,
            'first_seen', NEW.first_seen));
END;

CREATE TRIGGER history_topics_update AFTER UPDATE ON topics
WHEN OLD.id IS NOT NEW.id
       OR OLD.kind IS NOT NEW.kind
       OR OLD.title IS NOT NEW.title
       OR OLD.summary IS NOT NEW.summary
       OR OLD.source_url IS NOT NEW.source_url
       OR OLD.first_seen IS NOT NEW.first_seen
BEGIN
    INSERT INTO history (table_name, row_id, op, data)
    VALUES ('topics', NEW.id, 'U',
        json_object(
            'id', NEW.id,
            'kind', NEW.kind,
            'title', NEW.title,
            'summary', NEW.summary,
            'source_url', NEW.source_url,
            'first_seen', NEW.first_seen));
END;

CREATE TRIGGER history_topics_delete AFTER DELETE ON topics
BEGIN
    INSERT INTO history (table_name, row_id, op, data)
    VALUES ('topics', OLD.id, 'D',
        json_object(
            'id', OLD.id,
            'kind', OLD.kind,
            'title', OLD.title,
            'summary', OLD.summary,
            'source_url', OLD.source_url,
            'first_seen', OLD.first_seen));
END;

-- meetings

CREATE TRIGGER history_meetings_insert AFTER INSERT ON meetings
BEGIN
    INSERT INTO history (table_name, row_id, op, data)
    VALUES ('meetings', NEW.id, 'I',
        json_object(
            'id', NEW.id,
            'kind', NEW.kind,
            'city_id', NEW.city_id,
            'starts_at', NEW.starts_at,
            'ends_at', NEW.ends_at,
            'location', NEW.location,
            'contact', NEW.contact));
END;

CREATE TRIGGER history_meetings_update AFTER UPDATE ON meetings
WHEN OLD.id IS NOT NEW.id
       OR OLD.kind IS NOT NEW.kind
       OR OLD.city_id IS NOT NEW.city_id
       OR OLD.starts_at IS NOT NEW.starts_at
       OR OLD.ends_at IS NOT NEW.ends_at
       OR OLD.location IS NOT NEW.location
       OR OLD.contact IS NOT NEW.contact
BEGIN
    INSERT INTO history (table_name, row_id, op, data)
    VALUES ('meetings', NEW.id, 'U',
        json_object(
            'id', NEW.id,
            'kind', NEW.kind,
            'city_id', NEW.city_id,
            'starts_at', NEW.starts_at,
            'ends_at', NEW.ends_at,
            'location', NEW.location,
            'contact', NEW.contact));
END;

CREATE TRIGGER history_meetings_delete AFTER DELETE ON meetings
BEGIN
    INSERT INTO history (table_name, row_id, op, data)
    VALUES ('meetings', OLD.id, 'D',
        json_object(
            'id', OLD.id,
            'kind', OLD.kind,
            'city_id', OLD.city_id,
            'starts_at', OLD.starts_at,
            'ends_at', OLD.ends_at,
            'location', OLD.location,
            'contact', OLD.contact));
END;

-- bills

CREATE TRIGGER history_bills_insert AFTER INSERT ON bills
BEGIN
    INSERT INTO history (table_name, row_id, op, data)
    VALUES ('bills', NEW.id, 'I',
        json_object(
            'id', NEW.id,
            'kind', NEW.kind,
            'number', NEW.number,
            'session', NEW.session,
            'sponsors', NEW.sponsors,
            'introduced_on', NEW.introduced_on,
            'status', NEW.status));
END;

CREATE TRIGGER history_bills_update AFTER UPDATE ON bills
WHEN OLD.id IS NOT NEW.id
       OR OLD.kind IS NOT NEW.kind
       OR OLD.number IS NOT NEW.number
       OR OLD.session IS NOT NEW.session
       OR OLD.sponsors IS NOT NEW.sponsors
       OR OLD.introduced_on IS NOT NEW.introduced_on
       OR OLD.status IS NOT NEW.status
BEGIN
    INSERT INTO history (table_name, row_id, op, data)
    VALUES ('bills', NEW.id, 'U',
        json_object(
            'id', NEW.id,
            'kind', NEW.kind,
            'number', NEW.number,
            'session', NEW.session,
            'sponsors', NEW.sponsors,
            'introduced_on', NEW.introduced_on,
            'status', NEW.status));
END;

CREATE TRIGGER history_bills_delete AFTER DELETE ON bills
BEGIN
    INSERT INTO history (table_name, row_id, op, data)
    VALUES ('bills', OLD.id, 'D',
        json_object(
            'id', OLD.id,
            'kind', OLD.kind,
            'number', OLD.number,
            'session', OLD.session,
            'sponsors', OLD.sponsors,
            'introduced_on', OLD.introduced_on,
            'status', OLD.status));
END;

-- bodies

CREATE TRIGGER history_bodies_insert AFTER INSERT ON bodies
BEGIN
    INSERT INTO history (table_name, row_id, op, data)
    VALUES ('bodies', NEW.id, 'I',
        json_object(
            'id', NEW.id,
            'kind', NEW.kind,
            'slug', NEW.slug));
END;

CREATE TRIGGER history_bodies_update AFTER UPDATE ON bodies
WHEN OLD.id IS NOT NEW.id
       OR OLD.kind IS NOT NEW.kind
       OR OLD.slug IS NOT NEW.slug
BEGIN
    INSERT INTO history (table_name, row_id, op, data)
    VALUES ('bodies', NEW.id, 'U',
        json_object(
            'id', NEW.id,
            'kind', NEW.kind,
            'slug', NEW.slug));
END;

CREATE TRIGGER history_bodies_delete AFTER DELETE ON bodies
BEGIN
    INSERT INTO history (table_name, row_id, op, data)
    VALUES ('bodies', OLD.id, 'D',
        json_object(
            'id', OLD.id,
            'kind', OLD.kind,
            'slug', OLD.slug));
END;

-- topic_links

CREATE TRIGGER history_topic_links_insert AFTER INSERT ON topic_links
BEGIN
    INSERT INTO history (table_name, row_id, op, data)
    VALUES ('topic_links', NEW.from_id, 'I',
        json_object(
            'from_id', NEW.from_id,
            'from_kind', NEW.from_kind,
            'to_id', NEW.to_id,
            'to_kind', NEW.to_kind,
            'role', NEW.role,
            'ordinal', NEW.ordinal));
END;

CREATE TRIGGER history_topic_links_update AFTER UPDATE ON topic_links
WHEN OLD.from_id IS NOT NEW.from_id
       OR OLD.from_kind IS NOT NEW.from_kind
       OR OLD.to_id IS NOT NEW.to_id
       OR OLD.to_kind IS NOT NEW.to_kind
       OR OLD.role IS NOT NEW.role
       OR OLD.ordinal IS NOT NEW.ordinal
BEGIN
    INSERT INTO history (table_name, row_id, op, data)
    VALUES ('topic_links', NEW.from_id, 'U',
        json_object(
            'from_id', NEW.from_id,
            'from_kind', NEW.from_kind,
            'to_id', NEW.to_id,
            'to_kind', NEW.to_kind,
            'role', NEW.role,
            'ordinal', NEW.ordinal));
END;

CREATE TRIGGER history_topic_links_delete AFTER DELETE ON topic_links
BEGIN
    INSERT INTO history (table_name, row_id, op, data)
    VALUES ('topic_links', OLD.from_id, 'D',
        json_object(
            'from_id', OLD.from_id,
            'from_kind', OLD.from_kind,
            'to_id', OLD.to_id,
            'to_kind', OLD.to_kind,
            'role', OLD.role,
            'ordinal', OLD.ordinal));
END;
