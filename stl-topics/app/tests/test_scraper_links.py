import logging
import unittest
from datetime import date, datetime, timezone

from scraper import bills, bodies, ical, links
from tests.bill_fixtures import event_page
from tests.test_schema import DBTestCase, add_topic, count, link

NOW = datetime(2026, 12, 9, 18, 0, tzinfo=timezone.utc)
COMMITTEE = 'Budget and Public Employees Committee'


class ParseAgendaTests(unittest.TestCase):
    def test_linked_bills_are_heard_and_prose_ones_engrossed(self):
        agenda = links.parse_agenda(event_page(hears=['501', '502'], engrosses=['109AAIC', '110FS', '7']))
        self.assertEqual(agenda, links.Agenda(('501', '502'), ('109', '110', '7')))

    def test_a_page_with_no_bills(self):
        self.assertEqual(links.parse_agenda(event_page()), links.Agenda((), ()))

    def test_engrossing_the_following_bill(self):
        page = event_page(engrosses=['47', '57']).replace(
            b'engross Board Bill', b'engross the following Board Bill:</p><p>Board Bill')
        self.assertEqual(links.parse_agenda(page), links.Agenda((), ('47', '57')))

    def test_a_list_we_cannot_read_makes_it_incomplete(self):
        page = event_page().replace(
            b'<div></div>', b'<div>We will engross the following Board Bills: 5 and 6.</div>')
        self.assertFalse(links.parse_agenda(page).complete)

    def test_engrossing_worded_another_way_makes_it_incomplete(self):
        page = event_page().replace(b'<div></div>', b'<div>We will engross BB 5.</div>')
        self.assertFalse(links.parse_agenda(page).complete)

    def test_an_empty_bills_section_makes_it_incomplete(self):
        page = event_page().replace(b'<h2 id="resolutions">',
                                    b'<h2 id="bills">Board Bills</h2><h2 id="resolutions">')
        self.assertFalse(links.parse_agenda(page).complete)

    def test_a_link_we_do_not_recognize_makes_it_incomplete(self):
        page = event_page(hears=['501', '502']).replace(b'bbDetail=true&BBId=502', b'bill=502')
        agenda = links.parse_agenda(page)
        self.assertEqual(agenda.hears, ('501',))
        self.assertFalse(agenda.complete)
        self.assertIn('bill=502', agenda.unreadable[0])

    def test_a_page_that_is_not_an_event_is_an_error(self):
        with self.assertRaises(ValueError):
            links.parse_agenda(b'<h1>Page not found</h1>')


class LinkCase(DBTestCase):
    def setUp(self):
        self.conn = self.fresh_db()
        self.aldermen = add_topic(self.conn, 'body', 'Board of Aldermen', slug='aldermen')
        self.budget = add_topic(self.conn, 'body', COMMITTEE, slug='budget')
        link(self.conn, self.budget, 'body', self.aldermen, 'body', 'part_of')
        self.conn.execute("INSERT INTO body_matchers (body_id, field, pattern) "
                          "VALUES (?, 'title', 'budget and public employees')", (self.budget,))
        self.matchers = bodies.load_matchers(self.conn)

    def meeting(self, starts_at, key, body=None):
        m = add_topic(self.conn, 'meeting', 'Budget', starts_at=starts_at)
        self.conn.execute('INSERT INTO external_ids VALUES (?, ?, ?)', (ical.SOURCE, key, m))
        link(self.conn, m, 'meeting', body or self.budget, 'body', 'held_by')
        return m

    def bill(self, key, number, session='2026-2027'):
        b = add_topic(self.conn, 'bill', f'Bill {number}', number=number, session=session)
        self.conn.execute('INSERT INTO external_ids VALUES (?, ?, ?)', (bills.SOURCE, key, b))
        return b

    def links_of(self, meeting):
        return [tuple(r) for r in self.conn.execute(
            "SELECT role, to_id, ordinal FROM topic_links WHERE from_id = ? AND role <> 'held_by' "
            'ORDER BY role, ordinal, to_id', (meeting,))]


class UpcomingTests(LinkCase):
    def setUp(self):
        super().setUp()
        self.m = self.meeting('2026-12-15T17:00:00Z', '900')
        self.one, self.two = self.bill('501', '1'), self.bill('502', '2')
        self.page = event_page()

    def sync(self):
        return links.sync(self.conn, self.matchers, [], 60, lambda url: self.page, NOW)

    def test_links_follow_the_page(self):
        self.page = event_page(hears=['501'], engrosses=['2AAIC'])
        self.assertEqual(self.sync().added, 2)
        self.assertEqual(self.links_of(self.m), [('engrosses', self.two, 1), ('hears', self.one, 1)])
        self.page = event_page(hears=['502', '501'])
        result = self.sync()
        self.assertEqual((result.added, result.removed), (1, 1))
        self.assertEqual(self.links_of(self.m), [('hears', self.two, 1), ('hears', self.one, 2)])

    def test_an_unchanged_page_writes_nothing(self):
        self.page = event_page(hears=['501'])
        self.sync()
        before = count(self.conn, 'history')
        self.sync()
        self.assertEqual(count(self.conn, 'history'), before)

    def test_an_unknown_bill_is_skipped_and_nothing_is_removed(self):
        self.page = event_page(hears=['501'])
        self.sync()
        self.page = event_page(hears=['999', '502'])
        with self.assertLogs('scraper.links', logging.ERROR) as logged:
            result = self.sync()
        self.assertIn('UNMATCHED REFERENCE: event 900 lists BBId 999', logged.output[0])
        self.assertEqual((result.unresolved, result.removed), (1, 0))
        self.assertEqual(self.links_of(self.m), [('hears', self.one, 1), ('hears', self.two, 2)])

    def test_an_unreadable_link_is_reported_and_nothing_is_removed(self):
        self.page = event_page(hears=['501', '502'])
        self.sync()
        self.page = self.page.replace(b'bbDetail=true&BBId=502', b'bill=502')
        with self.assertLogs('scraper.links', logging.ERROR) as logged:
            result = self.sync()
        self.assertIn('UNMATCHED REFERENCE: event 900 has a link', logged.output[0])
        self.assertEqual(result.removed, 0)
        self.assertEqual(self.links_of(self.m), [('hears', self.one, 1), ('hears', self.two, 2)])

    def test_a_number_means_the_current_sessions_bill(self):
        self.bill('400', '2', session='2025-2026')
        self.page = event_page(engrosses=['2'])
        self.sync()
        self.assertEqual(self.links_of(self.m), [('engrosses', self.two, 1)])

    def test_a_page_that_cannot_be_read_changes_nothing(self):
        self.page = event_page(hears=['501'])
        self.sync()
        self.page = b'<h1>Error</h1>'
        with self.assertLogs('scraper.links', logging.ERROR):
            result = self.sync()
        self.assertEqual(result.failed_agendas, 1)
        self.assertEqual(self.links_of(self.m), [('hears', self.one, 1)])

    def test_only_upcoming_aldermanic_meetings_are_read(self):
        other = add_topic(self.conn, 'body', 'Preservation Board', slug='preservation_board')
        self.meeting('2026-12-01T17:00:00Z', '901')                  # past
        self.meeting('2026-12-16T17:00:00Z', '902', body=other)      # not aldermanic
        full_board = self.meeting('2026-12-18T16:00:00Z', '903', body=self.aldermen)
        asked = []
        links.sync(self.conn, self.matchers, [], 60, lambda url: asked.append(url) or self.page, NOW)
        self.assertEqual(asked, [links.EVENT_URL.format('900'), links.EVENT_URL.format('903')])
        self.assertEqual(self.links_of(full_board), [])


class PastTests(LinkCase):
    def setUp(self):
        super().setUp()
        self.one = self.bill('501', '1')

    def sync(self, *hearings, backlink=60):
        actions = tuple(bills.Action(on, 'Committee Hearing', COMMITTEE) for on in hearings)
        scraped = bills.Bill('501', '1', '2026-2027', 'Bill 1', None, None, None, None, '', actions)
        return links.sync(self.conn, self.matchers, [(self.one, scraped)], backlink,
                          lambda url: self.fail(f'no page should be read: {url}'), NOW)

    def test_a_hearing_links_to_the_meeting_on_that_day(self):
        # 8 pm in St. Louis on the 12th is the 13th in UTC.
        m = self.meeting('2026-11-13T02:00:00Z', '900')
        self.assertEqual(self.sync(date(2026, 11, 12)).added, 1)
        self.assertEqual(self.links_of(m), [('hears', self.one, None)])
        before = count(self.conn, 'history')
        self.assertEqual(self.sync(date(2026, 11, 12)).added, 0)
        self.assertEqual(count(self.conn, 'history'), before)

    def test_past_links_are_never_removed(self):
        m = self.meeting('2026-11-12T16:00:00Z', '900')
        self.sync(date(2026, 11, 12))
        self.sync()  # the timeline no longer says so
        self.assertEqual(self.links_of(m), [('hears', self.one, None)])

    def test_hearings_older_than_the_backlink_window_are_ignored(self):
        m = self.meeting('2026-10-09T16:00:00Z', '900')
        self.assertEqual(self.sync(date(2026, 10, 9), backlink=60).added, 0)
        self.assertEqual(self.links_of(m), [])
        self.assertEqual(self.sync(date(2026, 10, 9), backlink=61).added, 1)

    def test_no_meeting_that_day(self):
        with self.assertLogs('scraper.links', logging.ERROR) as logged:
            self.assertEqual(self.sync(date(2026, 11, 12)).no_meeting, 1)
        self.assertIn('UNMATCHED REFERENCE: bill 1 (BBId 501)', logged.output[0])

    def test_two_meetings_that_day_are_ambiguous(self):
        a = self.meeting('2026-11-12T16:00:00Z', '900')
        self.meeting('2026-11-12T20:00:00Z', '901')
        with self.assertLogs('scraper.links', logging.ERROR):
            result = self.sync(date(2026, 11, 12))
        self.assertEqual((result.ambiguous, result.added), (1, 0))
        self.assertEqual(self.links_of(a), [])


if __name__ == '__main__':
    unittest.main()
