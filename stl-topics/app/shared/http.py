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

"""Outbound HTTP: the User-Agent we send and which hosts go through the proxy."""

import urllib.parse
import urllib.request

from shared import config

# Hosts that block our VPS's IP range. Everything else (CivicClerk's API, for
# one) is fetched directly.
PROXIED_HOSTS = {'www.stlouis-mo.gov', 'stlouis-mo.gov'}


def user_agent():
    """Name ourselves and say where to find us (some sources 403 the library default)."""
    return f'stl-topics/0.1 (+{config.base_url()})'


def fetch_url(url):
    """The URL to actually request for ``url``: via the proxy if the host needs it."""
    base = config.proxy_base()
    if base and urllib.parse.urlsplit(url).hostname in PROXIED_HOSTS:
        return base + urllib.parse.quote(url, safe='')
    return url


def fetch(url, timeout=60):
    """GET ``url``, through the proxy if its host needs one; the body as bytes."""
    request = urllib.request.Request(fetch_url(url), headers={'User-Agent': user_agent()})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()
