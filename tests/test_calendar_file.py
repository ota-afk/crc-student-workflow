"""Add to calendar: the .ics file holds each deadline and recorded appointment, nothing else."""

from datetime import UTC, datetime

from test_flyover_app import APP, choose, live, signed_in_app  # noqa: F401  (live is a fixture)

from student_workflow.flyover_calendar import calendar_file

NOW = datetime(2026, 8, 14, 12, 0, tzinfo=UTC)
FEE = {'id': 'task_crc_fee_payment', 'title': 'Pay CRC tuition and fees', 'status': 'Ready',
       'due': {'due_on': '2026-08-14', 'rule_id': 'rule_fee'},
       'sources': [{'rule_id': 'rule_fee', 'url': 'https://crc.losrios.edu/fees'}]}
DMV = {'id': 'task_dmv_id', 'title': 'Apply for a California REAL ID card', 'status': 'Ready',
       'offices': [{'name': 'DMV, Sacramento South', 'address': '7201 Sky Pkwy, Sacramento',
                    'source_url': 'https://www.dmv.ca.gov/x'}]}


def unfold(ics: str) -> str:
    return ics.replace('\r\n ', '')


def test_a_deadline_is_an_all_day_event_with_a_reminder_and_its_source():
    ics = unfold(calendar_file([FEE], {}, NOW))
    assert ics.startswith('BEGIN:VCALENDAR\r\n') and ics.endswith('END:VCALENDAR\r\n')
    assert 'SUMMARY:Due: Pay CRC tuition and fees' in ics
    assert 'DTSTART;VALUE=DATE:20260814' in ics and 'DTEND;VALUE=DATE:20260815' in ics
    assert 'TRIGGER:-P1D' in ics and 'URL:https://crc.losrios.edu/fees' in ics
    assert 'UID:task_crc_fee_payment-due@flyover' in ics  # stable: importing again updates it


def test_an_appointment_is_timed_in_pacific_time_at_the_office():
    ics = unfold(calendar_file([DMV], {'task_dmv_id': {'date': '2026-08-20', 'time': '10:30'}}, NOW))
    assert 'DTSTART;TZID=America/Los_Angeles:20260820T103000' in ics
    assert 'DTEND;TZID=America/Los_Angeles:20260820T113000' in ics
    assert 'LOCATION:DMV\\, Sacramento South\\, 7201 Sky Pkwy\\, Sacramento' in ics
    assert 'BEGIN:VTIMEZONE' in ics
    untimed = unfold(calendar_file([DMV], {'task_dmv_id': {'date': '2026-08-20', 'time': None}}, NOW))
    assert 'DTSTART;VALUE=DATE:20260820' in untimed


def test_done_skipped_or_dateless_steps_add_nothing():
    assert calendar_file([{**FEE, 'status': 'Completed'}], {}, NOW) == ''
    assert calendar_file([{**FEE, 'skipped': True}], {}, NOW) == ''
    assert calendar_file([DMV], {}, NOW) == ''


def test_long_lines_are_folded_at_75_octets():
    long = {**FEE, 'title': 'Ü' * 60}
    for line in calendar_file([long], {}, NOW).split('\r\n'):
        assert len(line.encode()) <= 75


def test_the_route_and_the_open_step_offer_the_download(live):  # noqa: F811
    app = choose(signed_in_app(APP), 'task_crc_fee_payment')
    keys = {b.key for b in app.get('download_button')}
    assert {'fly_ics_all', 'fly_ics_task'} <= keys
