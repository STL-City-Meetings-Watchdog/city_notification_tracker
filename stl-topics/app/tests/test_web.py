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


class SplashPageTests(unittest.TestCase):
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

    def add(self, title, starts_at, missing_since=None):
        topic_id = self.conn.execute(
            "INSERT INTO topics (kind, title) VALUES ('meeting', ?)", (title,)).lastrowid
        self.conn.execute(
            'INSERT INTO meetings (id, starts_at, missing_since) VALUES (?, ?, ?)',
            (topic_id, starts_at, missing_since))

    def page(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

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

    def test_titles_are_escaped(self):
        self.add('<script>alert(1)</script>', '2026-12-08T15:00:00Z')
        self.assertNotIn('<script>', self.page())


if __name__ == '__main__':
    unittest.main()
