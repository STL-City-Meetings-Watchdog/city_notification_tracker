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
import sqlite3

from flask import Flask, render_template

import db

app = Flask(__name__)

BASE_URL = os.environ.get('BASE_URL', 'http://localhost:8000')

# Where topics.db lives. No default on purpose: docker-compose.yml sets it next
# to the volume mount, and locally you pass it (mkdir -p data; DATA_DIR=./data
# python main.py). A guessed default plus makedirs would turn a missing volume
# into a silently empty database inside the container.
DATA_DIR = os.environ.get('DATA_DIR')
if not DATA_DIR:
    raise RuntimeError('DATA_DIR is not set')
if not os.path.isdir(DATA_DIR):
    raise RuntimeError(f'DATA_DIR {DATA_DIR!r} is not a directory - is the volume mounted?')
DB_PATH = os.path.join(DATA_DIR, 'topics.db')

# Migrate at import so a bad schema crashes the container at startup (visible
# in the deploy) rather than on the first request. yoyo's lock makes this safe
# if more than one process starts at once.
db.migrate(DB_PATH)


@app.route('/')
def index():
    conn = db.connect(DB_PATH)
    try:
        migrations = db.applied_migrations(conn)
        counts = {row['kind']: row['n'] for row in conn.execute(
            'SELECT kind, COUNT(*) AS n FROM topics GROUP BY kind')}
    finally:
        conn.close()
    return render_template(
        'index.html',
        base_url=BASE_URL,
        db_path=DB_PATH,
        latest_migration=migrations[-1] if migrations else 'none',
        migration_count=len(migrations),
        counts=[(label, counts.get(kind, 0)) for kind, label in
                (('meeting', 'meetings'), ('bill', 'bills'), ('body', 'bodies'))],
        sqlite_version=sqlite3.sqlite_version,
    )


@app.route('/healthz')
def healthz():
    return 'ok\n', 200, {'Content-Type': 'text/plain'}


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 8000)), debug=True)
