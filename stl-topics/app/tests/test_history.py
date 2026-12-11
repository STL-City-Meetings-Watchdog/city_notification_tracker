import json
import unittest

from shared import db
from tests.test_schema import DBTestCase, add_topic, count, link


def history(conn, table=None):
    """The history rows so far, oldest first, as (table_name, row_id, op, data)."""
    return [(r['table_name'], r['row_id'], r['op'], json.loads(r['data']))
            for r in conn.execute('SELECT * FROM history ORDER BY id')
            if table is None or r['table_name'] == table]


class RecordingTests(DBTestCase):
    def setUp(self):
        self.conn = self.fresh_db()

    def meeting(self, **kw):
        return add_topic(self.conn, 'meeting', 'Budget Committee', starts_at='2026-10-08T18:30:00Z', **kw)

    def test_a_new_meeting_is_recorded_as_one_insert_per_table(self):
        m = self.meeting()
        rows = history(self.conn)
        self.assertEqual([(t, i, op) for t, i, op, _ in rows], [('topics', m, 'I'), ('meetings', m, 'I')])
        self.assertEqual(rows[0][3]['title'], 'Budget Committee')
        self.assertEqual(rows[1][3]['starts_at'], '2026-10-08T18:30:00Z')

    def test_an_update_records_the_new_row_and_leaves_the_old_one_in_place(self):
        m = self.meeting()
        self.conn.execute("UPDATE meetings SET starts_at = '2026-10-15T18:30:00Z' WHERE id = ?", (m,))
        meetings = history(self.conn, 'meetings')
        self.assertEqual([op for _, _, op, _ in meetings], ['I', 'U'])
        self.assertEqual([d['starts_at'] for *_, d in meetings],
                         ['2026-10-08T18:30:00Z', '2026-10-15T18:30:00Z'])

    def test_an_update_that_changes_nothing_records_nothing(self):
        m = self.meeting()
        before = count(self.conn, 'history')
        self.conn.execute('UPDATE topics SET title = title, summary = summary WHERE id = ?', (m,))
        self.conn.execute("UPDATE meetings SET starts_at = '2026-10-08T18:30:00Z' WHERE id = ?", (m,))
        self.assertEqual(count(self.conn, 'history'), before)

    def test_a_null_becoming_a_value_is_a_change(self):
        m = self.meeting()
        self.conn.execute("UPDATE topics SET summary = 'Reviews the budget' WHERE id = ?", (m,))
        last = history(self.conn, 'topics')[-1]
        self.assertEqual((last[2], last[3]['summary']), ('U', 'Reviews the budget'))

    def test_a_delete_records_everything_that_went_with_it(self):
        m = self.meeting()
        body = add_topic(self.conn, 'body', 'Budget', slug='budget')
        link(self.conn, m, 'meeting', body, 'body', 'held_by')
        before = count(self.conn, 'history')
        self.conn.execute('DELETE FROM topics WHERE id = ?', (m,))  # cascades to the meeting and the link
        gone = history(self.conn)[before:]
        self.assertEqual(sorted((t, i, op) for t, i, op, _ in gone),
                         sorted([('topics', m, 'D'), ('meetings', m, 'D'), ('topic_links', m, 'D')]))
        self.assertEqual([d['title'] for t, _, _, d in gone if t == 'topics'], ['Budget Committee'])

    def test_a_link_is_filed_under_the_topic_it_leaves(self):
        m = self.meeting()
        body = add_topic(self.conn, 'body', 'Budget', slug='budget')
        link(self.conn, m, 'meeting', body, 'body', 'held_by')
        (table, row_id, op, data), = history(self.conn, 'topic_links')
        self.assertEqual((table, row_id, op), ('topic_links', m, 'I'))
        self.assertEqual((data['to_id'], data['role']), (body, 'held_by'))

    def test_ids_increase_and_are_not_reused_after_the_newest_row_goes(self):
        self.meeting()
        newest = self.conn.execute('SELECT MAX(id) FROM history').fetchone()[0]
        self.conn.execute('DELETE FROM history WHERE id = ?', (newest,))
        self.meeting()
        self.assertGreater(self.conn.execute('SELECT MAX(id) FROM history').fetchone()[0], newest)

    def test_a_deleted_topics_id_is_never_given_to_a_new_topic(self):
        first = self.meeting()
        self.conn.execute('DELETE FROM topics WHERE id = ?', (first,))
        second = self.meeting()
        self.assertGreater(second, first)

    def test_a_rolled_back_change_leaves_no_history(self):
        with self.assertRaises(RuntimeError):
            with db.transaction(self.conn):
                self.conn.execute("INSERT INTO topics (kind, title) VALUES ('meeting', 'x')")
                raise RuntimeError('boom')
        self.assertEqual(count(self.conn, 'history'), 0)

    def test_changed_at_is_utc_text(self):
        self.meeting()
        stamp = self.conn.execute('SELECT changed_at FROM history').fetchone()[0]
        self.assertRegex(stamp, r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')

    def test_body_matchers_are_not_recorded(self):
        body = add_topic(self.conn, 'body', 'Budget', slug='budget')
        before = count(self.conn, 'history')
        self.conn.execute("INSERT INTO body_matchers (body_id, field, pattern) VALUES (?, 'title', 'x')", (body,))
        self.assertEqual(count(self.conn, 'history'), before)


# Every column of a tracked table is either one an UPDATE can change, which the
# test below changes to see that it is recorded, or one that cannot be changed
# (part of a key, or pinned by a CHECK or foreign key). A new column has to be
# put in one list or the other; the migration that adds it must also re-create
# the table's history triggers, and these tests fail until it has.
CHANGEABLE = {
    'topics': ['title', 'summary', 'source_url', 'first_seen'],
    'meetings': ['city_id', 'starts_at', 'ends_at', 'location', 'contact', 'missing_since'],
    'bills': ['number', 'session', 'sponsors', 'introduced_on', 'status'],
    'bodies': ['slug'],
    'topic_links': ['to_id', 'ordinal'],
}
FIXED = {
    'topics': ['id', 'kind'],
    'meetings': ['id', 'kind'],
    'bills': ['id', 'kind'],
    'bodies': ['id', 'kind'],
    'topic_links': ['from_id', 'from_kind', 'to_kind', 'role'],
}


class ColumnCoverageTests(DBTestCase):
    def setUp(self):
        self.conn = self.fresh_db()
        self.m = add_topic(self.conn, 'meeting', 'Budget Committee', starts_at='2026-10-08T18:30:00Z',
                           ends_at='2026-10-08T20:00:00Z', location='Room 208', contact='a@example.com')
        self.b1 = add_topic(self.conn, 'body', 'Budget', slug='budget')
        self.b2 = add_topic(self.conn, 'body', 'Legislation', slug='legislation')
        self.bill = add_topic(self.conn, 'bill', 'Speed humps', number='11', session='2026-2027',
                              sponsors='Jane Doe', introduced_on='2026-05-01', status='Introduced')
        link(self.conn, self.m, 'meeting', self.b1, 'body', 'held_by')

    def columns(self, table):
        return [r['name'] for r in self.conn.execute(f'PRAGMA table_info({table})')]

    def test_every_column_is_classified(self):
        for table in CHANGEABLE:
            with self.subTest(table=table):
                self.assertEqual(sorted(self.columns(table)),
                                 sorted(CHANGEABLE[table] + FIXED[table]),
                                 f'{table} changed: update its history triggers, then this list')

    def test_each_history_row_holds_every_column(self):
        for table in CHANGEABLE:
            with self.subTest(table=table):
                data = history(self.conn, table)[0][3]
                self.assertEqual(sorted(data), sorted(self.columns(table)))

    def test_changing_any_column_is_recorded(self):
        where = {'topics': ('id = ?', self.m), 'meetings': ('id = ?', self.m),
                 'bills': ('id = ?', self.bill),
                 'bodies': ('id = ?', self.b1), 'topic_links': ('from_id = ?', self.m)}
        new_values = {
            'title': 'Renamed', 'summary': 'A summary', 'source_url': 'https://example.com/x',
            'first_seen': '2020-01-01T00:00:00Z',
            'city_id': '77', 'starts_at': '2026-11-01T18:30:00Z', 'ends_at': '2026-11-01T20:00:00Z',
            'location': 'Room 99', 'contact': 'b@example.com', 'missing_since': '2026-10-01T00:00:00Z',
            'number': '12', 'session': '2027-2028', 'sponsors': 'John Roe',
            'introduced_on': '2026-06-01', 'status': 'Passed',
            'slug': 'budget_two', 'to_id': self.b2, 'ordinal': 7,
        }
        for table, columns in CHANGEABLE.items():
            for column in columns:
                with self.subTest(table=table, column=column):
                    clause, key = where[table]
                    before = count(self.conn, 'history')
                    self.conn.execute(f'UPDATE {table} SET {column} = ? WHERE {clause}',
                                      (new_values[column], key))
                    (t, _, op, data), = history(self.conn)[before:]
                    self.assertEqual((t, op, data[column]), (table, 'U', new_values[column]))


# Tables history deliberately does not track, and why. A new table must go here
# or in CHANGEABLE above; deciding is the point, so there is no default.
UNTRACKED = {
    'history': 'it is the record itself',
    'body_matchers': 'owned by body_db_seeds.yaml, which git already versions',
    'external_ids': 'a lookup from the source\'s key to a topic, with no state of its own',
    'fetches': 'changes on every scraper pass, and says nothing new about the topic',
}
MACHINERY = ('sqlite_', '_yoyo', 'yoyo_')   # SQLite's and the migrator's own tables


class TableCoverageTests(DBTestCase):
    """Every table is tracked or exempt, so a new one cannot quietly go unrecorded."""

    def setUp(self):
        self.conn = self.fresh_db()

    def tables(self):
        return sorted(r['name'] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
                      if not r['name'].startswith(MACHINERY))

    def triggers(self, table):
        return sorted(r['name'] for r in self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = ?", (table,)))

    def test_every_table_is_tracked_or_exempt(self):
        self.assertEqual(self.tables(), sorted([*CHANGEABLE, *UNTRACKED]),
                         'a table was added or dropped: give it history triggers and put it in '
                         'CHANGEABLE and FIXED, or exempt it in UNTRACKED with a reason')

    def test_a_tracked_table_has_all_three_triggers(self):
        for table in CHANGEABLE:
            with self.subTest(table=table):
                self.assertEqual(self.triggers(table),
                                 sorted(f'history_{table}_{op}' for op in ('insert', 'update', 'delete')))

    def test_an_exempt_table_has_no_triggers(self):
        for table in UNTRACKED:
            with self.subTest(table=table):
                self.assertEqual(self.triggers(table), [], f'{table} is exempt but has triggers')


if __name__ == '__main__':
    unittest.main()
