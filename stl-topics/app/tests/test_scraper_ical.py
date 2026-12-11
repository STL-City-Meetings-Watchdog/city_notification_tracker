import os
import unittest
from unittest import mock

from scraper import ical
from tests.ical_fixtures import feed, vevent


def parse_one(**kw):
    events = ical.parse_feed(feed(vevent(**kw))).events
    assert len(events) <= 1
    return events[0] if events else None


class ParseTests(unittest.TestCase):
    def test_reads_every_field(self):
        e = parse_one()
        self.assertEqual(e, ical.Event(
            city_id='55583',
            title='Public Infrastructure and Utilities Committee',
            description='Agenda to follow.',
            location='Kennedy Room 208',
            starts_at='2026-10-07T20:30:00Z',
            ends_at='2026-10-07T22:00:00Z',
            url='https://www.stlouis-mo.gov/events/eventdetails.cfm?Event_ID=55583',
            contact='Doe, Jane <jdoe@example.com>'))

    def test_times_follow_daylight_saving(self):
        summer = parse_one(start='DTSTART;TZID=America/Chicago:20261007T153000')   # CDT, UTC-5
        winter = parse_one(start='DTSTART;TZID=America/Chicago:20261203T140000')   # CST, UTC-6
        self.assertEqual(summer.starts_at, '2026-10-07T20:30:00Z')
        self.assertEqual(winter.starts_at, '2026-12-03T20:00:00Z')

    def test_a_time_with_no_zone_is_city_local(self):
        self.assertEqual(parse_one(start='DTSTART:20261203T140000').starts_at, '2026-12-03T20:00:00Z')

    def test_an_all_day_event_starts_at_local_midnight(self):
        self.assertEqual(parse_one(start='DTSTART;VALUE=DATE:20261203').starts_at, '2026-12-03T06:00:00Z')

    def test_a_missing_end_location_or_organizer_is_none(self):
        e = parse_one(end=None, location='', organizer=None)
        self.assertIsNone(e.ends_at)
        self.assertIsNone(e.location)
        self.assertIsNone(e.contact)

    def test_an_organizer_with_only_an_address(self):
        e = parse_one(organizer='ORGANIZER:MAILTO:someone@example.com')
        self.assertEqual(e.contact, 'someone@example.com')

    def test_the_key_is_the_event_id_from_the_url(self):
        self.assertEqual(parse_one(event_id='1234').city_id, '1234')

    def test_an_event_with_no_event_id_in_its_url_is_skipped_with_an_error(self):
        for url in (False, True):
            with self.subTest(url=url), self.assertLogs('scraper.ical', 'ERROR') as logs:
                feed_with = vevent(url=url)
                if url:
                    feed_with = feed_with.replace('Event_ID=55583', 'Other=55583')
                parsed = ical.parse_feed(feed(feed_with))
                self.assertEqual((parsed.events, parsed.skipped), ([], 1))
            self.assertIn('not stored', logs.output[0])

    def test_a_uid_that_does_not_match_the_event_id_is_warned_about_but_not_used(self):
        mismatched = vevent().replace('UID:STL-55583', 'UID:STL-99')
        with self.assertLogs('scraper.ical', 'WARNING') as logs:
            (e,) = ical.parse_feed(feed(mismatched)).events
        self.assertEqual(e.city_id, '55583')
        self.assertIn("'STL-99' does not match", logs.output[0])

    def test_a_matching_uid_says_nothing(self):
        with self.assertNoLogs('scraper.ical', 'WARNING'):
            parse_one()

    def test_an_event_with_no_title_is_skipped(self):
        with self.assertLogs('scraper.ical', 'WARNING'):
            self.assertIsNone(parse_one(summary=None))

    def test_unusable_events_are_counted(self):
        with self.assertLogs('scraper.ical', 'WARNING'):
            parsed = ical.parse_feed(feed(vevent('1'), vevent('2', summary=None)))
        self.assertEqual((len(parsed.events), parsed.skipped), (1, 1))

    def test_a_truncated_feed_is_an_error_not_a_short_one(self):
        data = feed(vevent('1'), vevent('2'))
        with self.assertRaises(ValueError):
            ical.parse_feed(data[:len(data) // 2])

    def test_an_empty_feed_has_no_events(self):
        self.assertEqual(ical.parse_feed(feed()), ([], 0))

    def test_an_unreadable_time_keeps_the_event_without_it_and_says_so(self):
        with self.assertLogs('scraper.ical', 'WARNING') as logs:
            e = parse_one(start='DTSTART:not-a-date')
        self.assertIsNone(e.starts_at)
        self.assertEqual(e.title, 'Public Infrastructure and Utilities Committee')
        self.assertIn('DTSTART', logs.output[0])

    def test_an_event_that_raises_is_skipped_and_the_others_survive(self):
        real = ical.parse_event

        def flaky(vevent):
            if str(vevent.get('uid')) == 'STL-2':
                raise ValueError('boom')
            return real(vevent)

        data = feed(vevent(event_id='1'), vevent(event_id='2'), vevent(event_id='3'))
        with mock.patch.object(ical, 'parse_event', flaky), \
                self.assertLogs('scraper.ical', 'ERROR') as logs:
            events, skipped = ical.parse_feed(data)
        self.assertEqual(([e.city_id for e in events], skipped), (['1', '3'], 1))
        self.assertIn('STL-2', logs.output[0])


class FetchTests(unittest.TestCase):
    URL = 'https://www.stlouis-mo.gov/customcf/endpoints/events/iCalGen.cfm?eventType=Meeting'

    def fetch(self, env, url=URL):
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch('urllib.request.urlopen') as urlopen:
            urlopen.return_value.__enter__.return_value.read.return_value = b'data'
            self.assertEqual(ical.fetch(url), b'data')
            return urlopen.call_args.args[0]

    def test_sends_an_identifying_user_agent(self):
        request = self.fetch({'PROXY_BASE': ''})
        self.assertEqual(request.full_url, self.URL)
        self.assertTrue(request.get_header('User-agent').startswith('stl-topics/'))

    def test_goes_through_the_proxy_when_one_is_configured(self):
        request = self.fetch({'PROXY_BASE': 'https://proxy.example/?url='})
        self.assertTrue(request.full_url.startswith('https://proxy.example/?url=https%3A%2F%2Fwww.stlouis-mo.gov'))

    def test_the_feed_urls_cover_every_event_type(self):
        urls = ical.feed_urls()
        self.assertEqual(len(urls), len(ical.EVENT_TYPES))
        self.assertIn('eventType=Aldermanic%20Committee%20Meeting', ' '.join(urls))


if __name__ == '__main__':
    unittest.main()
