"""Add to calendar: .ics files for a student's deadlines and the appointments they recorded.

Built here, from what the page already shows; nothing is sent anywhere. Deadlines are
all-day events and appointments are timed events in Pacific time (an appointment with no time
is all-day). Every event reminds a day before. UIDs are stable, so importing again updates an
event instead of adding a copy.
"""

from datetime import UTC, date, datetime, time, timedelta

TZID = 'America/Los_Angeles'
# The Pacific time zone, written out so calendars that don't know TZID names still agree.
VTIMEZONE = [
    'BEGIN:VTIMEZONE', f'TZID:{TZID}',
    'BEGIN:DAYLIGHT', 'TZOFFSETFROM:-0800', 'TZOFFSETTO:-0700', 'TZNAME:PDT',
    'DTSTART:19700308T020000', 'RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU', 'END:DAYLIGHT',
    'BEGIN:STANDARD', 'TZOFFSETFROM:-0700', 'TZOFFSETTO:-0800', 'TZNAME:PST',
    'DTSTART:19701101T020000', 'RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU', 'END:STANDARD',
    'END:VTIMEZONE',
]


def _text(value: str) -> str:
    """Escape a TEXT value (RFC 5545 3.3.11)."""
    return (value.replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,')
            .replace('\r\n', '\\n').replace('\n', '\\n'))


def _fold(line: str) -> str:
    """Fold a content line at 75 octets, never inside a UTF-8 character."""
    out, current = [], b''
    for char in line:
        encoded = char.encode()
        if len(current) + len(encoded) > (75 if not out else 74):
            out.append(current.decode())
            current = b''
        current += encoded
    out.append(current.decode())
    return '\r\n '.join(out)


def _source_url(task: dict, rule_id: str | None) -> str | None:
    return next((s.get('url') for s in task.get('sources') or []
                 if s.get('rule_id') == rule_id and s.get('url')), None)


def _event(uid: str, summary: str, start: list[str], description: str, url: str | None,
           location: str | None, stamp: str) -> list[str]:
    lines = ['BEGIN:VEVENT', f'UID:{uid}', f'DTSTAMP:{stamp}', *start,
             f'SUMMARY:{_text(summary)}', f'DESCRIPTION:{_text(description)}']
    if url:
        lines.append(f'URL:{url}')
    if location:
        lines.append(f'LOCATION:{_text(location)}')
    return lines + ['BEGIN:VALARM', 'ACTION:DISPLAY', 'TRIGGER:-P1D',
                    f'DESCRIPTION:{_text(summary)}', 'END:VALARM', 'END:VEVENT']


def _all_day(day: date) -> list[str]:
    return [f'DTSTART;VALUE=DATE:{day:%Y%m%d}',
            f'DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}']


def deadline_event(task: dict, stamp: str) -> list[str] | None:
    """The task's due date as an all-day event; None = no date, done or skipped."""
    due = task.get('due') or {}
    if not due.get('due_on') or task.get('status') == 'Completed' or task.get('skipped'):
        return None
    url = _source_url(task, due.get('rule_id'))
    note = 'Deadline from Flyover. Check the official page before you rely on it.'
    return _event(f'{task["id"]}-due@flyover', f'Due: {task["title"]}',
                  _all_day(date.fromisoformat(due['due_on'])),
                  note + (f' {url}' if url else ''), url, None, stamp)


def appointment_event(task: dict, appointment: dict | None, stamp: str) -> list[str] | None:
    """The appointment the student recorded; None = none, or the step is done."""
    if not appointment or not appointment.get('date') or task.get('status') == 'Completed':
        return None
    day = date.fromisoformat(appointment['date'])
    if appointment.get('time'):
        begin = datetime.combine(day, time.fromisoformat(appointment['time']))
        end = begin + timedelta(hours=1)
        start = [f'DTSTART;TZID={TZID}:{begin:%Y%m%dT%H%M%S}',
                 f'DTEND;TZID={TZID}:{end:%Y%m%dT%H%M%S}']
    else:
        start = _all_day(day)
    office = next(iter(task.get('offices') or []), {})
    url = office.get('source_url')
    note = 'Your own appointment note from Flyover. Nothing was booked by Flyover.'
    return _event(f'{task["id"]}-appt@flyover', f'Appointment: {task["title"]}', start,
                  note + (f' {url}' if url else ''), url,
                  ', '.join(x for x in (office.get('name'), office.get('address')) if x) or None,
                  stamp)


def calendar_file(tasks: list[dict], appointments: dict, now: datetime | None = None) -> str:
    """One .ics file with each task's deadline and appointment; '' = no dates at all."""
    stamp = (now or datetime.now(UTC)).strftime('%Y%m%dT%H%M%SZ')
    events = []
    for task in tasks:
        for event in (deadline_event(task, stamp),
                      appointment_event(task, appointments.get(task['id']), stamp)):
            if event:
                events.append(event)
    if not events:
        return ''
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Flyover//Student checklist//EN',
             'CALSCALE:GREGORIAN', 'METHOD:PUBLISH', *VTIMEZONE,
             *[line for event in events for line in event], 'END:VCALENDAR']
    return '\r\n'.join(_fold(line) for line in lines) + '\r\n'
