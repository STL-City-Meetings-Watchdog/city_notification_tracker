import unittest
from unittest import mock

from migrator import bodies as seeder
from scraper import bodies, ical, meetings
from tests.ical_fixtures import feed, vevent
from tests.test_schema import DBTestCase, count


def event(**kw):
    return ical.parse_feed(feed(vevent(**kw)))[0]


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
            'SELECT t.kind, t.title, t.source_url, m.starts_at, m.location, m.contact, e.source, e.key '
            'FROM topics t JOIN meetings m USING (id) JOIN external_ids e ON e.topic_id = t.id '
            'WHERE t.id = ?', (saved.topic_id,)).fetchone()
        self.assertEqual(tuple(row), (
            'meeting', 'Public Infrastructure and Utilities Committee',
            'https://www.stlouis-mo.gov/events/eventdetails.cfm?Event_ID=55583',
            '2026-10-07T20:30:00Z', 'Kennedy Room 208',
            'Doe, Jane <jdoe@example.com>', 'stlouis-mo.gov:event', '55583'))
        self.assertEqual(self.held_by(saved.topic_id), ['infrastructure'])

    def test_saving_again_updates_instead_of_duplicating(self):
        first = self.save()
        second = self.save(location='Room 99', start='DTSTART;TZID=America/Chicago:20261007T160000')
        self.assertFalse(second.created)
        self.assertEqual(second.topic_id, first.topic_id)
        self.assertEqual(count(self.conn, 'meetings'), 1)
        self.assertEqual(count(self.conn, 'external_ids'), 1)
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

    def test_a_failure_leaves_nothing_half_saved(self):
        with mock.patch.object(bodies, 'assign_bodies', side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                self.save()
        self.assertEqual(count(self.conn, 'meetings'), 0)
        self.assertEqual(count(self.conn, 'external_ids'), 0)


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
        return meetings.sync(self.conn, self.matchers, fetch=fetch, urls=list(feeds), **kw)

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
            if e.key == '2':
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
