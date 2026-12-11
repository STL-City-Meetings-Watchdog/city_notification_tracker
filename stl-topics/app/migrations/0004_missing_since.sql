-- depends: 0003_history
-- 0004_missing_since: notice a meeting that has left the city's calendar.
--
-- NULL normally. Set by the scraper to when it first found that a meeting still
-- in the future was in none of the feeds; cleared if the meeting comes back. It
-- means "no longer on the calendar", not "cancelled": the feed does not say why
-- an event went. Written only when that changes, so history records the going
-- and the coming back and nothing in between.
--
-- history's triggers name every column, so meetings' three are re-created.
-- History rows written before this migration have no missing_since key; read
-- an absent key as NULL.

ALTER TABLE meetings ADD COLUMN missing_since TEXT;

DROP TRIGGER history_meetings_insert;
DROP TRIGGER history_meetings_update;
DROP TRIGGER history_meetings_delete;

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
            'contact', NEW.contact,
            'missing_since', NEW.missing_since));
END;

CREATE TRIGGER history_meetings_update AFTER UPDATE ON meetings
WHEN OLD.id IS NOT NEW.id
       OR OLD.kind IS NOT NEW.kind
       OR OLD.city_id IS NOT NEW.city_id
       OR OLD.starts_at IS NOT NEW.starts_at
       OR OLD.ends_at IS NOT NEW.ends_at
       OR OLD.location IS NOT NEW.location
       OR OLD.contact IS NOT NEW.contact
       OR OLD.missing_since IS NOT NEW.missing_since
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
            'contact', NEW.contact,
            'missing_since', NEW.missing_since));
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
            'contact', OLD.contact,
            'missing_since', OLD.missing_since));
END;
