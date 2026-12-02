"""The office calendar on the Checklist tab: one month at a time of the student's semester,
each day open, closed (holiday), weekend or not confirmed, only from the office's sources."""

import html
from datetime import date

import pytest
from test_flyover_app import APP, live, open_checklist, signed_in_app  # noqa: F401
from test_streamlit import values

from student_workflow.flyover_appointments import day_status
from student_workflow.rules import load_rules

CHECKIN = 'task_school_checkin'


def office(office_id: str) -> dict:
    return next(o for o in load_rules().offices if o.office_id == office_id).model_dump(mode='json')


@pytest.mark.parametrize(('office_id', 'day', 'kind', 'short'), [
    ('crc_admissions_records', '2026-08-14', 'open', '8–4:30'),      # a Friday in its period
    ('crc_admissions_records', '2026-08-17', 'open', '8–5'),
    ('crc_admissions_records', '2026-08-15', 'weekend', 'Closed'),
    ('crc_admissions_records', '2026-09-07', 'closed', 'Closed'),    # Labor Day
    ('crc_admissions_records', '2026-12-21', 'open', '8–5'),         # winter recess, office open
    ('crc_admissions_records', '2026-12-28', 'closed', 'Closed'),    # winter recess
    ('crc_admissions_records', '2027-02-03', 'unknown', '?'),        # after its Fall period
    ('crc_international_students', '2026-08-14', 'unknown', '–'),   # publishes no hours
    ('crc_international_students', '2026-11-11', 'closed', 'Closed'),
    ('dmv_sacramento', '2026-08-14', 'unknown', '8–5?'),             # undated hours
    ('dmv_sacramento', '2026-12-25', 'closed', 'Closed'),            # DMV holiday
])
def test_each_day_comes_only_from_the_offices_sources(office_id, day, kind, short):
    status = day_status(office(office_id), day)
    assert (status['kind'], status['short']) == (kind, short)


def test_a_holiday_names_its_own_calendar_as_the_source():
    status = day_status(office('crc_admissions_records'), date(2027, 1, 18))
    assert status['detail'].startswith("Martin Luther King, Jr.'s Birthday")
    assert status['source'].endswith('spring-2027-academic-calendar')


def test_the_calendar_shows_only_the_semesters_months(live):  # noqa: F811
    app = open_checklist(signed_in_app(APP), CHECKIN)
    assert 'August 2026 · Fall 2026' in str([e.value for e in app.get('html')])
    assert app.button(key='fly_cal_prev').disabled
    for _ in range(4):
        app.button(key='fly_cal_next').click().run()
    assert 'December 2026 · Fall 2026' in str([e.value for e in app.get('html')])
    assert app.button(key='fly_cal_next').disabled


def test_picking_a_day_shows_its_hours_or_its_reason(live):  # noqa: F811
    app = open_checklist(signed_in_app(APP), CHECKIN)
    app.get('button_group')[0].set_value('crc_admissions_records').run()
    app.button(key='fly_cal_pick:2026-08-17').click().run()
    shown = values(app.markdown)
    assert '**Monday, August 17**' in shown
    assert any(v.startswith('Open 8:00 AM to 5:00 PM (Pacific time), in person') for v in shown)
    app.button(key='fly_cal_next').click().run()
    app.button(key='fly_cal_pick:2026-09-07').click().run()
    shown = [html.unescape(v) for v in values(app.markdown)]  # the detail is HTML-escaped
    assert any(v.startswith("Labor Day: 'offices will be closed'") for v in shown)


def test_tasks_without_an_office_have_no_calendar(live):  # noqa: F811
    app = open_checklist(signed_in_app(APP), 'task_i94_retrieval')
    assert '#### Office calendar' not in values(app.markdown)
