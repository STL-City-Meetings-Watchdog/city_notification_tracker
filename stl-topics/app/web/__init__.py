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

from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from flask import Flask, abort, render_template

from shared import config, db
from shared.city_time import CITY_TZ
from web import meeting_highlights, meetings


def create_app(clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
    """``clock`` returns the present as an aware datetime; tests replace it."""
    app = Flask(__name__)

    db_path = config.db_path()
    # Crash at startup (visible in the deploy) rather than on the first request
    # if the migrate step has not run.
    db.require_current_schema(db_path)

    @app.route('/')
    def index():
        today = clock().astimezone(CITY_TZ).date()
        labels = {today: 'Today', today + timedelta(days=1): 'Tomorrow'}
        days = []
        conn = db.connect(db_path)
        try:
            for day in meeting_highlights.days_to_highlight(today):
                listings = meeting_highlights.on_day(conn, day)
                # Nobody expects weekend meetings, so say nothing when there are none.
                if listings or not meeting_highlights.is_weekend(day):
                    days.append((labels.get(day), day, listings))
        finally:
            conn.close()
        return render_template('index.html', days=days)

    @app.route('/meetings/<city_id>')
    def meeting(city_id):
        conn = db.connect(db_path)
        try:
            found = meetings.find(conn, city_id)
        finally:
            conn.close()
        if found is None:
            abort(404)
        return render_template('meeting.html', meeting=found)

    @app.errorhandler(404)
    def not_found(error):
        return render_template('not_found.html'), 404

    @app.route('/healthz')
    def healthz():
        return 'ok\n', 200, {'Content-Type': 'text/plain'}

    return app
