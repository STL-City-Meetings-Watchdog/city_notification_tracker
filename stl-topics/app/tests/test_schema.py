import re
import sqlite3
import tempfile
import unittest
from pathlib import Path

import migrator
from shared import db
from shared.link_role import LinkRole

MIGRATIONS_DIR = db.MIGRATIONS_DIR


class DBTestCase(unittest.TestCase):
    def fresh_db(self):
        """A migrated database in a temp dir (yoyo needs a real file)."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "test.db"
        migrator.migrate(path)
        conn = db.connect(path)
        self.addCleanup(conn.close)  # runs before tmp.cleanup
        return conn


def add_topic(conn, kind, title="t", **ext):
    """Insert a topics row plus its extension row, the way app code must."""
    with db.transaction(conn):
        tid = conn.execute(
            "INSERT INTO topics (kind, title) VALUES (?, ?)", (kind, title)
        ).lastrowid
        table = {"meeting": "meetings", "bill": "bills", "body": "bodies"}[kind]
        if kind == "meeting":
            ext.setdefault("city_id", f"9{tid}")  # required; any value will do
        cols = ["id"] + list(ext.keys())
        conn.execute(
            f'INSERT INTO {table} ({", ".join(cols)}) '
            f'VALUES ({", ".join("?" * len(cols))})',
            [tid, *ext.values()],
        )
    return tid


def link(conn, from_id, from_kind, to_id, to_kind, role, **kw):
    conn.execute(
        "INSERT INTO topic_links (from_id, from_kind, to_id, to_kind, role, ordinal) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (from_id, from_kind, to_id, to_kind, role, kw.get("ordinal")),
    )


def count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


class ConnectionSettings(unittest.TestCase):
    def test_foreign_keys_are_on(self):
        conn = db.connect(":memory:")
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)

    def test_wal_and_busy_timeout_on_a_real_file(self):
        with tempfile.TemporaryDirectory() as d:
            conn = db.connect(Path(d) / "x.db")
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0], 5000)
            conn.close()


class Migrations(DBTestCase):
    def test_applies_and_is_idempotent(self):
        conn = self.fresh_db()
        ids = db.applied_migrations(conn)
        self.assertEqual(ids[0], "0001_topics")
        n = len(list(MIGRATIONS_DIR.glob("*.sql")))
        self.assertEqual(len(ids), n)
        # Same file, second run: nothing to do, nothing breaks.
        path = conn.execute("PRAGMA database_list").fetchone()["file"]
        migrator.migrate(path)
        self.assertEqual(db.applied_migrations(conn), ids)

    def test_applied_migrations_before_any_migration_is_empty(self):
        conn = db.connect(":memory:")
        self.addCleanup(conn.close)
        self.assertEqual(db.applied_migrations(conn), [])

    def test_a_failing_migration_leaves_no_partial_ddl_and_is_not_recorded(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "0001_ok.sql").write_text("CREATE TABLE a (x);")
            (Path(d) / "0002_bad.sql").write_text(
                "-- depends: 0001_ok\nCREATE TABLE b (x);\nCREATE TABLE a (x);"
            )
            path = Path(d) / "x.db"
            with self.assertRaises(sqlite3.Error):
                migrator.migrate(path, directory=d)
            conn = db.connect(path)
            self.assertEqual(db.applied_migrations(conn), ["0001_ok"])
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            self.assertIn("a", tables)
            self.assertNotIn("b", tables)  # rolled back with the rest of 0002
            conn.close()

    def test_transaction_helper_rolls_back_on_error(self):
        conn = self.fresh_db()
        with self.assertRaises(RuntimeError):
            with db.transaction(conn):
                conn.execute("INSERT INTO topics (kind, title) VALUES ('body', 'x')")
                raise RuntimeError("boom")
        self.assertEqual(count(conn, "topics"), 0)


class ClassTableInheritance(DBTestCase):
    def setUp(self):
        self.conn = self.fresh_db()

    def test_each_kind_round_trips_through_a_join(self):
        m = add_topic(
            self.conn, "meeting", "Board of Estimate", starts_at="2026-11-24T16:00:00Z"
        )
        b = add_topic(self.conn, "bill", "BB105", number="105", session="2025-2026")
        o = add_topic(self.conn, "body", "Board of Aldermen", slug="aldermen")
        row = self.conn.execute(
            "SELECT t.title, m.starts_at FROM topics t JOIN meetings m ON m.id = t.id WHERE t.id = ?",
            (m,),
        ).fetchone()
        self.assertEqual(
            (row["title"], row["starts_at"]),
            ("Board of Estimate", "2026-11-24T16:00:00Z"),
        )
        self.assertEqual(
            self.conn.execute("SELECT number FROM bills WHERE id = ?", (b,)).fetchone()[
                0
            ],
            "105",
        )
        self.assertEqual(
            self.conn.execute("SELECT slug FROM bodies WHERE id = ?", (o,)).fetchone()[
                0
            ],
            "aldermen",
        )

    def test_first_seen_defaults_to_utc_timestamp(self):
        t = add_topic(self.conn, "body", "x")
        fs = self.conn.execute(
            "SELECT first_seen FROM topics WHERE id = ?", (t,)
        ).fetchone()[0]
        self.assertRegex(fs, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_unknown_kind_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO topics (kind, title) VALUES ('rfp', 'x')")

    def test_extension_row_needs_a_topic(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO meetings (id, city_id) VALUES (12345, '1')")

    def test_extension_row_must_match_the_topics_kind(self):
        bill = add_topic(self.conn, "bill", "BB1")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO meetings (id, city_id) VALUES (?, '1')", (bill,))
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO bodies (id) VALUES (?)", (bill,))

    def test_extension_kind_column_cannot_be_overridden(self):
        # Even with an explicit kind that satisfies the composite FK, an
        # extension table must refuse a topic of any other kind.
        for table, own_kind in [
            ("meetings", "meeting"),
            ("bills", "bill"),
            ("bodies", "body"),
        ]:
            for other in {"meeting", "bill", "body"} - {own_kind}:
                with self.subTest(table=table, other=other):
                    tid = self.conn.execute(
                        "INSERT INTO topics (kind, title) VALUES (?, ?)", (other, "x")
                    ).lastrowid
                    with self.assertRaises(sqlite3.IntegrityError):
                        self.conn.execute(
                            f"INSERT INTO {table} (id, kind) VALUES (?, ?)",
                            (tid, other),
                        )

    def test_one_extension_row_per_topic(self):
        meeting = add_topic(self.conn, "meeting", "m")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO meetings (id, city_id) VALUES (?, '1')", (meeting,))

    def test_a_meeting_needs_a_city_id_and_it_is_unique(self):
        tid = self.conn.execute("INSERT INTO topics (kind, title) VALUES ('meeting', 'x')").lastrowid
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO meetings (id) VALUES (?)", (tid,))
        add_topic(self.conn, "meeting", "a", city_id="55")
        second = self.conn.execute("INSERT INTO topics (kind, title) VALUES ('meeting', 'b')").lastrowid
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO meetings (id, city_id) VALUES (?, '55')", (second,))
        self.assertEqual(count(self.conn, "meetings"), 1)

    def test_deleting_a_topic_deletes_its_extension_row(self):
        meeting = add_topic(self.conn, "meeting", "m")
        self.conn.execute("DELETE FROM topics WHERE id = ?", (meeting,))
        self.assertEqual(count(self.conn, "meetings"), 0)

    def test_body_slug_is_unique_but_optional(self):
        add_topic(self.conn, "body", "a", slug="sldc")
        add_topic(self.conn, "body", "b")
        add_topic(self.conn, "body", "c")  # two NULL slugs are fine
        with self.assertRaises(sqlite3.IntegrityError):
            add_topic(self.conn, "body", "d", slug="sldc")
        self.assertEqual(count(self.conn, "bodies"), 3)  # the failed insert rolled back


class TopicLinks(DBTestCase):
    def setUp(self):
        self.conn = self.fresh_db()
        self.meeting = add_topic(self.conn, "meeting", "m")
        self.bill = add_topic(self.conn, "bill", "b")
        self.body = add_topic(self.conn, "body", "parent")
        self.sub = add_topic(self.conn, "body", "child")

    def test_the_legal_roles(self):
        link(self.conn, self.meeting, "meeting", self.body, "body", "held_by")
        link(self.conn, self.meeting, "meeting", self.bill, "bill", "hears", ordinal=3)
        link(self.conn, self.sub, "body", self.body, "body", "part_of")
        self.assertEqual(count(self.conn, "topic_links"), 3)

    def test_a_meeting_may_hear_and_engross_the_same_bill(self):
        link(self.conn, self.meeting, "meeting", self.bill, "bill", "hears")
        link(self.conn, self.meeting, "meeting", self.bill, "bill", "engrosses")
        self.assertEqual(count(self.conn, "topic_links"), 2)

    def test_role_with_wrong_kinds_rejected(self):
        bad = [
            (self.meeting, "meeting", self.bill, "bill", "held_by"),
            (self.body, "body", self.bill, "bill", "hears"),
            (self.body, "body", self.bill, "bill", "engrosses"),
            (self.meeting, "meeting", self.body, "body", "engrosses"),
            (self.bill, "bill", self.body, "body", "part_of"),
            (self.body, "body", self.meeting, "meeting", "held_by"),  # backwards
        ]
        for args in bad:
            with self.subTest(args=args), self.assertRaises(sqlite3.IntegrityError):
                link(self.conn, *args)

    def test_unknown_role_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            link(self.conn, self.meeting, "meeting", self.body, "body", "friends_with")

    def test_takes_up_is_no_longer_a_role(self):
        with self.assertRaises(sqlite3.IntegrityError):
            link(self.conn, self.meeting, "meeting", self.bill, "bill", "takes_up")

    def test_declared_kind_must_match_the_real_topic(self):
        # self.bill is a bill; claiming it is a meeting must fail the FK.
        with self.assertRaises(sqlite3.IntegrityError):
            link(self.conn, self.bill, "meeting", self.body, "body", "held_by")

    def test_declared_target_kind_must_match_the_real_topic(self):
        # self.bill is a bill; claiming the target is a body must fail the FK.
        with self.assertRaises(sqlite3.IntegrityError):
            link(self.conn, self.meeting, "meeting", self.bill, "body", "held_by")

    def test_self_link_and_duplicates_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            link(self.conn, self.body, "body", self.body, "body", "part_of")
        link(self.conn, self.sub, "body", self.body, "body", "part_of")
        with self.assertRaises(sqlite3.IntegrityError):
            link(self.conn, self.sub, "body", self.body, "body", "part_of")

    def test_deleting_an_endpoint_removes_only_the_links(self):
        link(self.conn, self.meeting, "meeting", self.body, "body", "held_by")
        link(self.conn, self.meeting, "meeting", self.bill, "bill", "hears")
        self.conn.execute("DELETE FROM topics WHERE id = ?", (self.body,))
        self.assertEqual(count(self.conn, "topic_links"), 1)
        self.assertEqual(count(self.conn, "meetings"), 1)  # the meeting itself survives

    def test_deleting_a_parent_body_does_not_delete_child_bodies(self):
        link(self.conn, self.sub, "body", self.body, "body", "part_of")
        self.conn.execute("DELETE FROM topics WHERE id = ?", (self.body,))
        self.assertEqual(count(self.conn, "bodies"), 1)


class LinkRoles(DBTestCase):
    def test_the_enum_lists_exactly_the_roles_the_schema_allows(self):
        sql = self.fresh_db().execute(
            "SELECT sql FROM sqlite_master WHERE name = 'topic_links'").fetchone()[0]
        self.assertEqual(set(re.findall(r"role = '(\w+)'", sql)), {role.value for role in LinkRole})


class ExternalIds(DBTestCase):
    def setUp(self):
        self.conn = self.fresh_db()

    def test_lookup_by_source_key(self):
        t = add_topic(self.conn, "meeting", "m")
        self.conn.execute(
            "INSERT INTO external_ids VALUES ('stlouis-mo.gov:bill', '55773', ?)", (t,)
        )
        found = self.conn.execute(
            "SELECT topic_id FROM external_ids WHERE source = ? AND key = ?",
            ("stlouis-mo.gov:bill", "55773"),
        ).fetchone()[0]
        self.assertEqual(found, t)

    def test_source_key_identifies_one_topic(self):
        a = add_topic(self.conn, "meeting", "a")
        b = add_topic(self.conn, "meeting", "b")
        self.conn.execute(
            "INSERT INTO external_ids VALUES ('civicclerk:event', '4676', ?)", (a,)
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO external_ids VALUES ('civicclerk:event', '4676', ?)", (b,)
            )

    def test_same_key_in_different_sources_is_fine_and_topic_may_have_many(self):
        t = add_topic(self.conn, "meeting", "m")
        self.conn.execute(
            "INSERT INTO external_ids VALUES ('stlouis-mo.gov:bill', '4060', ?)", (t,)
        )
        self.conn.execute(
            "INSERT INTO external_ids VALUES ('civicclerk:event', '4060', ?)", (t,)
        )
        self.conn.execute(
            "INSERT INTO external_ids VALUES ('civicclerk:v8-meeting', '2458', ?)", (t,)
        )
        self.assertEqual(count(self.conn, "external_ids"), 3)

    def test_needs_a_real_topic_and_cascades(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO external_ids VALUES ('x', '1', 999)")
        t = add_topic(self.conn, "bill", "b")
        self.conn.execute(
            "INSERT INTO external_ids VALUES ('stlouis-mo.gov:bill', '17943', ?)", (t,)
        )
        self.conn.execute("DELETE FROM topics WHERE id = ?", (t,))
        self.assertEqual(count(self.conn, "external_ids"), 0)


if __name__ == "__main__":
    unittest.main()
