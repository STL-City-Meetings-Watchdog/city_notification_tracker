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

import sqlite3

from flask import Flask, render_template

from shared import config, db


def create_app():
    app = Flask(__name__)

    base_url = config.base_url()
    db_path = config.db_path()
    # Crash at startup (visible in the deploy) rather than on the first request
    # if the migrate step has not run.
    db.require_current_schema(db_path)

    @app.route('/')
    def index():
        conn = db.connect(db_path)
        try:
            migrations = db.applied_migrations(conn)
            counts = {row['kind']: row['n'] for row in conn.execute(
                'SELECT kind, COUNT(*) AS n FROM topics GROUP BY kind')}
        finally:
            conn.close()
        return render_template(
            'index.html',
            base_url=base_url,
            db_path=db_path,
            latest_migration=migrations[-1] if migrations else 'none',
            migration_count=len(migrations),
            counts=[(label, counts.get(kind, 0)) for kind, label in
                    (('meeting', 'meetings'), ('bill', 'bills'), ('body', 'bodies'))],
            sqlite_version=sqlite3.sqlite_version,
        )

    @app.route('/healthz')
    def healthz():
        return 'ok\n', 200, {'Content-Type': 'text/plain'}

    return app
