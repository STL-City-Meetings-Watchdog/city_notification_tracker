import json
import unittest
from unittest import mock

from migrator import bodies as seeder
from scraper import bodies, ical, meetings
from tests.ical_fixtures import feed, vevent
from tests.test_history import history
from tests.test_schema import DBTestCase, count

# "Now" for the sync tests: before the fixtures' meetings, whatever today is.
NOW = '2026-10-01T00:00:00Z'


def event(**kw):
    return ical.parse_feed(feed(vevent(**kw))).events[0]


class SaveMeetingTests(DBTestCase):
    def setUp(self):
        self.conn = self.fresh_db()
        seeder.seed(self.conn, seeder.load())
        self.matchers = bodies.load_matchers(self.conn)

    def save(self, **kw):
        return meetings.save_meeting(self.conn, self.matchers, event(**kw))

    def held_by(self, topic_id):
        return sorted(r[0] for r in self.conn.execute(
            "SELECT b.slug FROM topic_links l JOIN bodies b ON b.id = l.to_id "
            "WHERE l.role = 'held_by' AND l.from_id = ?", (topic_id,)))

    def test_creates_the_topic_its_meeting_its_id_and_its_body(self):
        saved = self.save()
        self.assertTrue(saved.created)
        self.assertEqual(saved.bodies, ['infrastructure'])
        row = self.conn.execute(
            'SELECT t.kind, t.title, t.source_url, m.starts_at, m.location, m.contact, m.city_id '
            'FROM topics t JOIN meetings m USING (id) '
            'WHERE t.id = ?', (saved.topic_id,)).fetchone()
        self.assertEqual(tuple(row), (
            'meeting', 'Public Infrastructure and Utilities Committee',
            'https://www.stlouis-mo.gov/events/eventdetails.cfm?Event_ID=55583',
            '2026-10-07T20:30:00Z', 'Kennedy Room 208',
            'Doe, Jane <jdoe@example.com>', '55583'))
        self.assertEqual(self.held_by(saved.topic_id), ['infrastructure'])

    def test_saving_again_updates_instead_of_duplicating(self):
        first = self.save()
        second = self.save(location='Room 99', start='DTSTART;TZID=America/Chicago:20261007T160000')
        self.assertFalse(second.created)
        self.assertEqual(second.topic_id, first.topic_id)
        self.assertEqual(count(self.conn, 'meetings'), 1)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM topics WHERE kind = 'meeting'").fetchone()[0], 1)
        row = self.conn.execute('SELECT starts_at, location FROM meetings WHERE id = ?',
                                (first.topic_id,)).fetchone()
        self.assertEqual(tuple(row), ('2026-10-07T21:00:00Z', 'Room 99'))

    def test_a_changed_title_moves_the_meeting_to_its_new_body(self):
        first = self.save(summary='Public Safety Committee')
        self.assertEqual(self.held_by(first.topic_id), ['public_safety'])
        self.save(summary='Budget & Public Employees Committee')
        self.assertEqual(self.held_by(first.topic_id), ['budget'])

    def test_the_description_can_identify_a_committee(self):
        saved = self.save(summary='Special Meeting',
                          description='This Board of Aldermen committee meeting will be held...')
        self.assertEqual(saved.bodies, ['aldermen'])

    def test_a_meeting_no_body_claims_is_still_saved(self):
        saved = self.save(summary='Library Board')
        self.assertEqual(saved.bodies, [])
        self.assertEqual(self.held_by(saved.topic_id), [])
        self.assertEqual(count(self.conn, 'meetings'), 1)

    def test_other_fields_on_the_topic_are_not_clobbered(self):
        saved = self.save()
        self.conn.execute("UPDATE topics SET summary = 'written elsewhere' WHERE id = ?",
                          (saved.topic_id,))
        self.save(summary='Public Infrastructure and Utilities')
        self.assertEqual(
            self.conn.execute('SELECT summary FROM topics WHERE id = ?', (saved.topic_id,)).fetchone()[0],
            'written elsewhere')

    def test_every_save_notes_when_the_meeting_was_fetched(self):
        topic_id = self.save().topic_id
        self.conn.execute("UPDATE fetches SET fetched_at = '2000-01-01T00:00:00Z'")
        changes = count(self.conn, 'history')
        self.save()
        (row,) = self.conn.execute('SELECT topic_id, fetched_at FROM fetches').fetchall()
        self.assertEqual(row['topic_id'], topic_id)
        self.assertRegex(row['fetched_at'], r'^20[2-9]\d-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        self.assertEqual(count(self.conn, 'history'), changes)

    def test_a_reschedule_is_recorded_with_the_old_and_the_new_time(self):
        first = self.save()
        self.save(start='DTSTART;TZID=America/Chicago:20261014T153000')
        times = [(op, d['starts_at']) for _, _, op, d in history(self.conn, 'meetings')]
        self.assertEqual(times, [('I', '2026-10-07T20:30:00Z'), ('U', '2026-10-14T20:30:00Z')])
        self.assertEqual({row_id for _, row_id, _, _ in history(self.conn, 'meetings')}, {first.topic_id})

    def test_saving_the_same_event_again_records_nothing(self):
        self.save()
        before = count(self.conn, 'history')
        self.save()
        self.assertEqual(count(self.conn, 'history'), before)

    def test_a_change_of_title_that_moves_the_body_is_recorded_for_both(self):
        first = self.save(summary='Public Safety Committee')
        before = count(self.conn, 'history')
        self.save(summary='Budget & Public Employees Committee')
        changes = [(t, op) for t, _, op, _ in history(self.conn)[before:]]
        self.assertEqual(sorted(changes),
                         [('topic_links', 'D'), ('topic_links', 'I'), ('topics', 'U')])
        self.assertEqual(self.held_by(first.topic_id), ['budget'])

    def test_a_failure_leaves_nothing_half_saved(self):
        with mock.patch.object(bodies, 'reconcile_held_by', side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                self.save()
        self.assertEqual(count(self.conn, 'meetings'), 0)


class SyncTests(DBTestCase):
    def setUp(self):
        self.conn = self.fresh_db()
        seeder.seed(self.conn, seeder.load())
        self.matchers = bodies.load_matchers(self.conn)

    def sync(self, feeds, **kw):
        """Run a sync over ``feeds``: {url: bytes, or an exception to raise}."""
        def fetch(url):
            value = feeds[url]
            if isinstance(value, Exception):
                raise value
            return value
        kw.setdefault('now', NOW)
        return meetings.sync(self.conn, self.matchers, fetch=fetch, urls=list(feeds), **kw)

    def test_an_event_with_no_event_id_is_not_stored_and_holds_back_missing_detection(self):
        self.sync({'a': feed(vevent('1'))}, now='2026-10-01T00:00:00Z')
        unusable = vevent('2', url=False)
        with self.assertLogs('scraper.ical', 'ERROR'):
            report = self.sync({'a': feed(unusable)})  # meeting 1 is gone from the feed
        self.assertEqual(report.skipped_events, 1)
        self.assertEqual(count(self.conn, 'meetings'), 1)
        self.assertEqual(self.missing(), {})  # not a clean pass, so nothing is flagged

    def missing(self):
        """{event key: missing_since} for the meetings flagged as missing."""
        return dict(self.conn.execute(
            'SELECT city_id, missing_since FROM meetings WHERE missing_since IS NOT NULL'))

    def changes_since(self, mark):
        """What history gained after id ``mark``: (event key, table, op, detail), sorted.

        detail is {column: (before, after)} for an update, the body's slug for a
        link, and None for a new row.
        """
        key = dict(self.conn.execute('SELECT id, city_id FROM meetings'))
        slug = dict(self.conn.execute('SELECT id, slug FROM bodies'))
        changes = []
        for row in self.conn.execute('SELECT * FROM history WHERE id > ? ORDER BY id', (mark,)):
            data, detail = json.loads(row['data']), None
            if row['table_name'] == 'topic_links':
                detail = slug[data['to_id']]
            elif row['op'] == 'U':
                before = json.loads(self.conn.execute(
                    'SELECT data FROM history WHERE table_name = ? AND row_id = ? AND id < ? '
                    'ORDER BY id DESC LIMIT 1',
                    (row['table_name'], row['row_id'], row['id'])).fetchone()['data'])
                detail = {c: (before[c], v) for c, v in data.items() if before[c] != v}
            changes.append((key[row['row_id']], row['table_name'], row['op'], detail))
        return sorted(changes, key=lambda change: change[:3])

    def test_a_changed_feed_records_exactly_what_changed(self):
        unchanged = vevent('1')
        self.sync({'a': feed(
            unchanged,
            vevent('2', summary='Public Safety Committee'),
            vevent('3', summary='Budget & Public Employees Committee'),
            vevent('4', summary='Public Safety Committee'),
            vevent('5'),
        )})
        mark = self.conn.execute('SELECT MAX(id) FROM history').fetchone()[0]

        self.sync({'a': feed(
            unchanged,
            vevent('2', summary='Public Safety Committee', location='Room 99',  # rescheduled
                   start='DTSTART;TZID=America/Chicago:20261014T153000',
                   end='DTEND;TZID=America/Chicago:20261014T170000'),
            vevent('3', summary='CANCELLED - Budget & Public Employees Committee'),
            vevent('4', summary='Budget & Public Employees Committee'),  # now another body's
            # '5' has dropped out of the feed
            vevent('6', summary='Library Board'),  # new, and no body claims it
        )})

        self.assertEqual(self.changes_since(mark), [
            ('2', 'meetings', 'U', {
                'starts_at': ('2026-10-07T20:30:00Z', '2026-10-14T20:30:00Z'),
                'ends_at': ('2026-10-07T22:00:00Z', '2026-10-14T22:00:00Z'),
                'location': ('Kennedy Room 208', 'Room 99'),
            }),
            ('3', 'topics', 'U', {'title': ('Budget & Public Employees Committee',
                                            'CANCELLED - Budget & Public Employees Committee')}),
            ('4', 'topic_links', 'D', 'public_safety'),
            ('4', 'topic_links', 'I', 'budget'),
            ('4', 'topics', 'U', {'title': ('Public Safety Committee',
                                            'Budget & Public Employees Committee')}),
            ('5', 'meetings', 'U', {'missing_since': (None, NOW)}),
            ('6', 'meetings', 'I', None),
            ('6', 'topics', 'I', None),
        ])
        # Nothing for '1', which did not change. '5' is flagged and kept.
        self.assertEqual(count(self.conn, 'meetings'), 6)

    def test_a_second_pass_over_an_unchanged_feed_records_nothing(self):
        feeds = {'a': feed(vevent('1'), vevent('2', summary='Library Board'))}
        self.sync(feeds)
        before = count(self.conn, 'history')
        self.sync(feeds)
        self.assertEqual(count(self.conn, 'history'), before)

    def test_a_meeting_that_leaves_the_feeds_is_flagged_once(self):
        self.sync({'a': feed(vevent('1'), vevent('2'))})
        with self.assertLogs('scraper.meetings', 'INFO') as logs:
            result = self.sync({'a': feed(vevent('1'))})
        self.assertEqual((result.newly_missing, self.missing()), (1, {'2': NOW}))
        self.assertTrue(any('no longer in any feed' in line for line in logs.output))
        later = self.sync({'a': feed(vevent('1'))}, now='2026-10-02T00:00:00Z')
        self.assertEqual((later.newly_missing, self.missing()), (0, {'2': NOW}))

    def test_a_meeting_that_comes_back_is_no_longer_missing(self):
        both = {'a': feed(vevent('1'), vevent('2'))}
        self.sync(both)
        self.sync({'a': feed(vevent('1'))})
        mark = self.conn.execute('SELECT MAX(id) FROM history').fetchone()[0]
        self.sync(both)
        self.assertEqual(self.missing(), {})
        self.assertEqual(self.changes_since(mark), [('2', 'meetings', 'U', {'missing_since': (NOW, None)})])

    def test_a_past_meeting_leaving_the_feeds_is_not_flagged(self):
        self.sync({'a': feed(vevent('1'), vevent('2'))})  # both on 7 October
        result = self.sync({'a': feed(vevent('1'))}, now='2026-12-07T00:00:00Z')
        self.assertEqual((result.newly_missing, self.missing()), (0, {}))

    def test_a_meeting_still_in_another_feed_is_not_missing(self):
        self.sync({'a': feed(vevent('1'), vevent('2')), 'b': feed()})
        self.sync({'a': feed(vevent('1')), 'b': feed(vevent('2'))})
        self.assertEqual(self.missing(), {})

    def test_nothing_is_flagged_after_a_pass_that_was_not_clean(self):
        self.sync({'a': feed(vevent('1')), 'b': feed(vevent('2'))})
        whole = feed(vevent('1'), vevent('3'))
        broken = {
            'a feed that cannot be fetched': {'a': feed(vevent('1')), 'b': OSError('timed out')},
            'a truncated feed': {'a': feed(vevent('1')), 'b': whole[:len(whole) // 2]},
            'an event that cannot be used': {'a': feed(vevent('1'), vevent('2', summary=None))},
        }
        for what, feeds in broken.items():
            with self.subTest(what), self.assertLogs('scraper', 'WARNING') as logs:
                result = self.sync(feeds)
            self.assertEqual((result.newly_missing, self.missing()), (0, {}))
            self.assertTrue(any('not looking for missing' in line for line in logs.output))

    def test_empty_feeds_are_taken_at_their_word(self):
        self.sync({'a': feed(vevent('1')), 'b': feed(vevent('2'))})
        result = self.sync({'a': feed(), 'b': feed()})
        self.assertEqual((result.newly_missing, self.missing()), (2, {'1': NOW, '2': NOW}))

    def test_nothing_is_flagged_when_a_meeting_could_not_be_saved(self):
        self.sync({'a': feed(vevent('1'), vevent('2'))})
        with mock.patch.object(meetings, 'save_meeting', side_effect=RuntimeError('boom')), \
                self.assertLogs('scraper.meetings', 'WARNING'):
            self.sync({'a': feed(vevent('1'))})
        self.assertEqual(self.missing(), {})

    def test_counts_new_then_existing_meetings(self):
        feeds = {'a': feed(vevent('1'), vevent('2', summary='Library Board'))}
        first = self.sync(feeds)
        self.assertEqual((first.created, first.updated, first.unmatched), (2, 0, 1))
        second = self.sync(feeds)
        self.assertEqual((second.created, second.updated, second.unmatched), (0, 2, 1))
        self.assertEqual(count(self.conn, 'meetings'), 2)

    def test_a_meeting_in_two_feeds_is_saved_once(self):
        result = self.sync({'a': feed(vevent('1')), 'b': feed(vevent('1'))})
        self.assertEqual((result.created, result.updated), (1, 0))

    def test_a_broken_feed_does_not_stop_the_others(self):
        with self.assertLogs('scraper.meetings', 'ERROR'):
            result = self.sync({'a': OSError('timed out'), 'b': feed(vevent('1'))})
        self.assertEqual((result.failed_feeds, result.created), (1, 1))

    def test_a_meeting_that_cannot_be_saved_does_not_stop_the_rest(self):
        real = meetings.save_meeting

        def flaky(conn, matchers, e):
            if e.city_id == '2':
                raise RuntimeError('boom')
            return real(conn, matchers, e)

        with mock.patch.object(meetings, 'save_meeting', flaky), \
                self.assertLogs('scraper.meetings', 'ERROR'):
            result = self.sync({'a': feed(vevent('1'), vevent('2'), vevent('3'))})
        self.assertEqual((result.created, result.failed_events), (2, 1))

    def test_a_new_meeting_with_no_body_is_noted_once(self):
        feeds = {'a': feed(vevent('1', summary='Library Board'))}
        with self.assertLogs('scraper.meetings', 'INFO') as logs:
            self.sync(feeds)
        self.assertTrue(any('Library Board' in line and 'no body' in line for line in logs.output))
        with self.assertLogs('scraper.meetings', 'INFO') as again:
            self.sync(feeds)
        self.assertFalse(any('no body' in line for line in again.output))


if __name__ == '__main__':
    unittest.main()
