#
# Copyright (C) 2026 city_notification_tracker contributors
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.

import os
import re
import shutil
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from migrator import migrate
from shared import db
from tests.test_schema import add_topic, link
from web import create_app

# 8 PM on Tuesday, December 8 in St. Louis; already December 9 in UTC.
NOW = datetime(2026, 12, 9, 2, 0, tzinfo=timezone.utc)

# The days of December 2026 to show, by the day the page is viewed. The 7th is a
# Monday, so the 12th and 13th are a weekend.
#     viewed: (with no meetings at all, with meetings every day)
EXPECTED_DAYS = {
    7: ([7, 8], [7, 8]),
    8: ([8, 9], [8, 9]),
    9: ([9, 10], [9, 10]),
    10: ([10, 11], [10, 11, 12]),
    11: ([11, 14], [11, 12, 13, 14]),
    12: ([14, 15], [12, 13, 14, 15]),
    13: ([14, 15], [13, 14, 15]),
}


class WebTestCase(unittest.TestCase):
    def setUp(self):
        data_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data_dir)
        path = os.path.join(data_dir, 'topics.db')
        migrate(path)
        self.conn = db.connect(path)
        self.addCleanup(self.conn.close)
        self.now = NOW
        with mock.patch.dict(os.environ, {'DATA_DIR': data_dir}):
            self.client = create_app(clock=lambda: self.now).test_client()

    def add(self, title, starts_at, **columns):
        return add_topic(self.conn, 'meeting', title, starts_at=starts_at, **columns)

    def page(self, path='/'):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)


class SplashPageTests(WebTestCase):
    def sections(self):
        """The text of each day's section, in page order."""
        return self.page().split('<section>')[1:]

    def days_shown(self, viewed):
        """The December days on the page, viewed at noon on December ``viewed``."""
        self.now = datetime(2026, 12, viewed, 18, 0, tzinfo=timezone.utc)
        return [int(n) for n in re.findall(r'day, December (\d+)</h2>', self.page())]

    def test_which_days_show_when_there_are_no_meetings(self):
        for viewed, (expected, _) in EXPECTED_DAYS.items():
            with self.subTest(viewed=viewed):
                self.assertEqual(self.days_shown(viewed), expected)

    def test_which_days_show_when_every_day_has_a_meeting(self):
        for n in range(14):
            day = date(2026, 12, 7) + timedelta(days=n)
            self.add(f'Meeting {day}', f'{day}T18:00:00Z')
        for viewed, (_, expected) in EXPECTED_DAYS.items():
            with self.subTest(viewed=viewed):
                self.assertEqual(self.days_shown(viewed), expected)

    def test_a_weekend_day_shows_only_if_it_has_a_meeting(self):
        self.add('Sunday Retreat', '2026-12-13T18:00:00Z')
        self.assertEqual(self.days_shown(11), [11, 13, 14])

    def test_only_today_and_tomorrow_are_labelled(self):
        self.now = datetime(2026, 12, 11, 18, 0, tzinfo=timezone.utc)  # Friday
        today, monday = self.sections()
        self.assertIn('Today &middot; Friday', today)
        self.assertIn('<h2>Monday, December 14</h2>', monday)
        self.assertNotIn('Tomorrow', self.page())

    def test_days_are_st_louis_days(self):
        self.add('Last night', '2026-12-08T05:59:00Z')    # Dec 7, 11:59 PM
        self.add('Early today', '2026-12-08T06:01:00Z')   # Dec 8, 12:01 AM
        self.add('Late today', '2026-12-09T05:59:00Z')    # Dec 8, 11:59 PM
        self.add('Early tomorrow', '2026-12-09T06:01:00Z')
        self.add('Day after', '2026-12-10T06:01:00Z')
        today, tomorrow = self.sections()
        self.assertIn('Today &middot; Tuesday, December 8', today)
        self.assertIn('Tomorrow &middot; Wednesday, December 9', tomorrow)
        self.assertIn('Early today', today)
        self.assertIn('Late today', today)
        self.assertIn('Early tomorrow', tomorrow)
        self.assertNotIn('Last night', self.page())
        self.assertNotIn('Day after', self.page())

    def test_sorted_by_start_then_title_and_shown_in_local_time(self):
        self.add('Zoo Board', '2026-12-08T15:00:00Z')
        self.add('Afternoon', '2026-12-08T20:30:00Z')
        self.add('airport Commission', '2026-12-08T15:00:00Z')
        today = self.sections()[0]
        self.assertLess(today.index('airport Commission'), today.index('Zoo Board'))
        self.assertLess(today.index('Zoo Board'), today.index('Afternoon'))
        self.assertIn('9:00 AM', today)
        self.assertIn('2:30 PM', today)

    def test_a_date_with_no_time_is_all_day(self):
        self.add('Retreat', '2026-12-08T06:00:00Z')
        today = self.sections()[0]
        self.assertIn('All day', today)
        self.assertNotIn('12:00 AM', today)

    def test_a_missing_meeting_says_so(self):
        self.add('Gone', '2026-12-09T16:00:00Z', missing_since='2026-12-07T00:00:00Z')
        today, tomorrow = self.sections()
        self.assertIn('No longer on the city', tomorrow)
        self.assertNotIn('No longer on the city', today)

    def test_a_weekday_with_nothing_says_so(self):
        today, tomorrow = self.sections()
        self.assertIn('We know of no meetings', today)
        self.assertIn('We know of no meetings', tomorrow)

    def test_a_title_links_to_the_meetings_page(self):
        self.add('Linked', '2026-12-08T15:00:00Z', city_id='55872')
        self.assertIn('<a href="/meetings/55872">Linked</a>', self.page())

    def test_titles_are_escaped(self):
        self.add('<script>alert(1)</script>', '2026-12-08T15:00:00Z')
        self.assertNotIn('<script>', self.page())


class MeetingPageTests(WebTestCase):
    def meeting(self, city_id='55872', starts_at='2026-12-10T17:00:00Z', **columns):
        return self.add('Legislation and Rules Meeting', starts_at, city_id=city_id, **columns)

    def bill(self, topic_id, number, role, ordinal=None):
        bill_id = add_topic(self.conn, 'bill', f'Board Bill {number}',
                            number=number, session='2026-2027')
        link(self.conn, topic_id, 'meeting', bill_id, 'bill', role, ordinal=ordinal)

    def show(self):
        return self.page('/meetings/55872')

    def test_name_date_and_time_with_the_zone_of_that_day(self):
        self.meeting()
        self.meeting(city_id='2', starts_at='2026-07-09T16:00:00Z')
        page = self.show()
        self.assertIn('StL Topics', page)
        self.assertIn('<h2>Legislation and Rules Meeting</h2>', page)
        self.assertIn('Thursday, December 10, 2026 - 11:00 AM CST', page)
        self.assertIn('Thursday, July 9, 2026 - 11:00 AM CDT', self.page('/meetings/2'))

    def test_a_meeting_with_a_date_only_or_no_time(self):
        self.meeting(starts_at='2026-12-10T06:00:00Z')
        self.meeting(city_id='2', starts_at=None)
        self.assertIn('Thursday, December 10, 2026 - All day', self.show())
        self.assertIn('Date and time not listed', self.page('/meetings/2'))

    def test_bills_are_listed_by_role_then_agenda_position(self):
        m = self.meeting()
        self.bill(m, '107', 'hears', 2)
        self.bill(m, '12', 'hears')          # from a bill's timeline: no position
        self.bill(m, '110', 'hears', 1)
        self.bill(m, '105', 'engrosses', 1)
        listed = re.findall(r'<li>(.*?)</li>', self.show())
        self.assertEqual(listed, ['engrosses bb105', 'hears bb110', 'hears bb107', 'hears bb12'])

    def test_no_bill_links_does_not_claim_there_are_no_bills(self):
        self.meeting()
        self.assertIn('We know of no board bills linked to this meeting', self.show())

    def test_only_web_addresses_are_linked(self):
        m = self.meeting()
        for url, linked in (('https://www.stlouis-mo.gov/events/x', True),
                            ('javascript:alert(1)', False), ('http://[', False)):
            with self.subTest(url=url):
                self.conn.execute('UPDATE topics SET source_url = ? WHERE id = ?', (url, m))
                self.assertEqual('City meeting page' in self.show(), linked)

    def test_a_missing_meeting_says_so(self):
        self.meeting(missing_since='2026-12-07T00:00:00Z')
        self.assertIn('No longer on the city', self.show())

    def test_fetched_updated_and_first_seen(self):
        m = self.meeting()
        self.conn.execute("UPDATE topics SET first_seen = '2026-07-01T17:00:00Z' WHERE id = ?", (m,))
        # Backdate the history so far, then make one change to what the page shows.
        self.conn.execute("UPDATE history SET changed_at = '2026-07-01T17:00:00Z'")
        self.conn.execute("UPDATE meetings SET starts_at = '2026-12-10T18:00:00Z' WHERE id = ?", (m,))
        self.conn.execute("UPDATE history SET changed_at = '2026-12-02T15:30:00Z' "
                          'WHERE id = (SELECT MAX(id) FROM history)')
        # Our own matching of the meeting to a body is not city news.
        body = add_topic(self.conn, 'body', 'Legislation', slug='legislation')
        link(self.conn, m, 'meeting', body, 'body', 'held_by')
        page = self.show()
        self.assertIn('Last Fetched: Not recorded', page)
        self.assertIn('Last Updated: <time datetime="2026-12-02T09:30:00-06:00">'
                      'December 2, 2026 - 9:30 AM CST</time>', page)
        self.assertIn('July 1, 2026 - 12:00 PM CDT', page)

        self.conn.execute("INSERT INTO fetches VALUES (?, '2026-12-09T14:05:00Z')", (m,))
        self.assertIn('December 9, 2026 - 8:05 AM CST', self.show())

    def test_a_new_bill_link_is_an_update(self):
        m = self.meeting()
        self.conn.execute("UPDATE history SET changed_at = '2026-07-01T17:00:00Z'")
        self.bill(m, '105', 'hears', 1)
        self.assertNotIn('Last Updated: <time datetime="2026-07-01', self.show())

    def test_an_unknown_meeting_is_not_found(self):
        self.meeting(city_id='1')
        response = self.client.get('/meetings/55872')
        self.assertEqual(response.status_code, 404)
        self.assertIn('StL Topics', response.get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()
