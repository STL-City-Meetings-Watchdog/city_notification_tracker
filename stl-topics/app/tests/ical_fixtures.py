"""iCal text shaped like the city's feeds, for the scraper tests."""

HEADER = """BEGIN:VCALENDAR
VERSION:2.0
PRODID: -//SunStar Media//iCalUS//EN
X-WR-TIMEZONE:US/Chicago
BEGIN:VTIMEZONE
TZID:America/Chicago
BEGIN:STANDARD
DTSTART:20061101T020000
RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=1SU;BYMONTH=11
TZOFFSETFROM:-0500
TZOFFSETTO:-0600
TZNAME:Central Standard Time
END:STANDARD
BEGIN:DAYLIGHT
DTSTART:20060301T020000
RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=2SU;BYMONTH=3
TZOFFSETFROM:-0600
TZOFFSETTO:-0500
TZNAME:Daylight Savings Time
END:DAYLIGHT
END:VTIMEZONE
"""

FOOTER = 'END:VCALENDAR\n'


def vevent(event_id='55583', summary='Public Infrastructure and Utilities Committee',
           start='DTSTART;TZID=America/Chicago:20261007T153000',
           end='DTEND;TZID=America/Chicago:20261007T170000',
           location='Kennedy Room 208', description='Agenda to follow.',
           organizer='ORGANIZER;CN=Doe\\, Jane:MAILTO:jdoe@example.com',
           url=True, uid=True):
    """One VEVENT. Pass None for a property to leave it out."""
    lines = ['BEGIN:VEVENT']
    if uid:
        lines.append(f'UID:STL-{event_id}')
    if url:
        lines.append(f'URL:https://www.stlouis-mo.gov/events/eventdetails.cfm?Event_ID={event_id}')
    if summary is not None:
        lines.append(f'SUMMARY:{summary}')
    for prop in (start, end, organizer):
        if prop:
            lines.append(prop)
    if location is not None:
        lines.append(f'LOCATION:{location}')
    if description is not None:
        lines.append(f'DESCRIPTION:{description}')
    lines.append('END:VEVENT')
    return '\n'.join(lines) + '\n'


def feed(*events):
    """A whole calendar, as bytes the way a fetch returns it."""
    return (HEADER + ''.join(events) + FOOTER).encode('utf-8')
