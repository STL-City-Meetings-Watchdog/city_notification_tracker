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

"""The roles a ``topic_links`` row can have."""

from enum import StrEnum


class LinkRole(StrEnum):
    """Reading "from --role--> to". The schema's CHECK (0001_topics.sql) lists the
    same four; tests/test_schema.py fails if the two differ."""

    HELD_BY = 'held_by'        # meeting -> body: which body convened it
    HEARS = 'hears'            # meeting -> bill: takes it up for a hearing
    ENGROSSES = 'engrosses'    # meeting -> bill: is to engross it
    PART_OF = 'part_of'        # body -> body: a sub-body and its parent
