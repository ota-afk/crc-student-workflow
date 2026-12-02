"""Small steps inside each task (rules-file `steps`), the appointment the student records, and
the prompt to mark a task done once every step is ticked."""

import json
from datetime import date, time

import pytest
from pydantic import ValidationError
from test_flyover_app import APP, live, open_checklist, shown_status, signed_in_app  # noqa: F401
from test_streamlit import values

from student_workflow.config import rules_path
from student_workflow.contract import StudentProfile
from student_workflow.engine import resolve
from student_workflow.rules import RulesFile, load_rules

CHECKIN, DMV, SEVIS = 'task_school_checkin', 'task_dmv_id', 'task_sevis_fee'


def steps(school_id='crc', task_id=CHECKIN):
    profile = StudentProfile(student_id='t', institution='x', visa_type='F-1',
                             arrival_date=date(2026, 8, 11), has_ssn=False, school_id=school_id)
    task = next(t for t in resolve(load_rules(), profile, date(2026, 8, 14)).workflow
                if t.id == task_id)
    return task


def test_every_task_has_sourced_steps():
    rules = load_rules()
    for task in rules.tasks:
        assert task.steps, task.id
        assert all(rules.rule(step.rule_id).source_url for step in task.steps)


def test_a_crc_student_gets_crcs_check_in_steps_and_no_generic_ones():
    task = steps('crc')
    assert [s.id for s in task.steps] == ['welcome_packet', 'documents', 'book', 'report']
    assert {s.rule_id for s in task.steps} <= {s.rule_id for s in task.sources}


def test_another_school_gets_the_generic_check_in_steps():
    assert [s.id for s in steps('allan_hancock_college').steps] == ['contact_dso', 'follow']
    assert [s.id for s in steps(None).steps] == ['contact_dso', 'follow']


def test_steps_carry_their_rules_verification():
    assert all(s.verification_status == 'needs_verification' for s in steps().steps)


@pytest.mark.parametrize(('change', 'message'), [
    (lambda t: t['steps'].append(dict(t['steps'][0])), 'duplicate step'),
    (lambda t: t['steps'][0].update(rule_id='rule_not_real'), 'cites unknown rule'),
    (lambda t: t['steps'][0].update(kind='later'), 'Input should be'),
])
def test_malformed_steps_are_rejected(change, message):
    raw = json.loads(rules_path().read_text(encoding='utf-8'))
    change(next(t for t in raw['tasks'] if t['id'] == SEVIS))
    with pytest.raises(ValidationError, match=message):
        RulesFile.model_validate(raw)


# ---- The page ----

def tick_all(app, task_id):
    for box in [b for b in app.checkbox if b.key.startswith((f'flyover_step:{task_id}:',
                                                             f'flyover_doc:{task_id}:'))]:
        app.checkbox(key=box.key).check().run()
    return app


def test_steps_are_grouped_prepare_book_do(live):  # noqa: F811
    app = open_checklist(signed_in_app(APP), DMV)
    shown = values(app.markdown)
    order = [label for label in (':material/inventory_2: **Prepare**', ':material/event: **Book**',
                                 ':material/check_circle: **Go and do it**') if label in shown]
    assert len(order) == 3 and [shown.index(x) for x in order] == sorted(shown.index(x) for x in order)
    labels = [b.label for b in app.checkbox]
    # The residency document is already a step (same source), so it is listed once.
    assert len([label for label in labels if 'residency documents' in label
                or 'address documents' in label]) == 1
    assert any(label.startswith('Book a First-time REAL ID Application appointment.') for label in labels)


def test_ticking_every_step_offers_to_mark_the_task_done(live):  # noqa: F811
    app = open_checklist(signed_in_app(APP), SEVIS)
    assert not [b for b in app.button if b.key == 'fly_steps_done']
    tick_all(app, SEVIS)
    assert any(v.startswith('3 of 3 steps ticked') for v in values(app.caption))
    assert 'Everything here is ticked. Is this step done?' in values(app.success)
    assert shown_status(app, 'flyover_checklist_status') == 'Ready'  # never automatic
    app.button(key='fly_steps_done').click().run()
    assert shown_status(app, 'flyover_checklist_status') == 'Completed'


def test_an_appointment_on_a_holiday_is_flagged_and_shown_on_the_route(live):  # noqa: F811
    app = open_checklist(signed_in_app(APP), DMV)
    app.date_input(key=f'fly_appt_day:{DMV}').set_value(date(2026, 9, 7)).run()  # Labor Day
    assert any('is closed on Mon, Sep 7' in v and 'Labor Day' in v for v in values(app.warning))
    app.time_input(key=f'fly_appt_time:{DMV}').set_value(time(10, 0)).run()
    assert app.session_state['appointments'][DMV] == {'date': '2026-09-07', 'time': '10:00'}
    html = ' '.join(str(e.value) for e in app.get('html'))
    assert '📅 Sep 7, 10:00 AM' in html


def test_an_appointment_outside_open_hours_is_flagged(live):  # noqa: F811
    app = open_checklist(signed_in_app(APP), CHECKIN)  # Admissions and Records: Mon 8-5
    app.date_input(key=f'fly_appt_day:{CHECKIN}').set_value(date(2026, 8, 17)).run()
    assert not values(app.warning)
    app.time_input(key=f'fly_appt_time:{CHECKIN}').set_value(time(17, 30)).run()
    assert any('is open 8:00 AM to 5:00 PM on Mon, Aug 17, so 5:30 PM is outside' in v
               for v in values(app.warning))
    app.button(key=f'fly_appt_clear:{CHECKIN}').click().run()
    assert CHECKIN not in app.session_state['appointments']
