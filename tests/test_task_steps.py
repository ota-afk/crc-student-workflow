"""Small steps inside each task (rules-file `steps`, or its guide when it has one), the appointment the student records, and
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
    """Tick every step and document. Steps appear one at a time (ticking one shows the
    next), so keep going until nothing unticked is left."""
    while unticked := [b for b in app.checkbox if not b.value and b.key.startswith(
            (f'flyover_step:{task_id}:', f'flyover_doc:{task_id}:'))]:
        app.checkbox(key=unticked[0].key).check().run()
    return app


def step_boxes(app, task_id):
    return [b for b in app.checkbox if b.key.startswith(f'flyover_step:{task_id}:')]


def test_steps_appear_one_at_a_time_in_prepare_book_do_order(live, monkeypatch, tmp_path):  # noqa: F811
    # No guides on file: the rules-file steps are the list (a task with a guide shows the
    # guide instead, tested in test_flyover_checklist.py).
    monkeypatch.setenv('GUIDES_PATH', str(tmp_path))
    app = open_checklist(signed_in_app(APP), DMV)
    assert len(step_boxes(app, DMV)) == 1  # only the first step to start with
    seen = []
    while True:
        boxes = step_boxes(app, DMV)
        seen = [b.key for b in boxes]
        if all(b.value for b in boxes):
            break
        app.button(key='fly_step_next').click().run()  # "Done · next step" ticks and moves on
    task = next(t for t in app.session_state['flyover_data']['workflow'] if t['id'] == DMV)
    kinds = {step['id']: step['kind'] for step in task['steps']}
    order = [kinds[key.rsplit(':', 1)[1]] for key in seen]
    rank = {'prepare': 0, 'book': 1, 'do': 2}
    assert len(seen) == len(task['steps']) and order == sorted(order, key=rank.get)
    labels = [b.label for b in app.checkbox]
    assert any(label.startswith('Book a First-time REAL ID Application appointment.') for label in labels)
    # The residency documents: once as a step to do, once in Before you go to pack.
    residency = lambda key: [b for b in app.checkbox if b.key.startswith(key)
                             and ('residency documents' in b.label or 'address documents' in b.label)]
    assert len(residency(f'flyover_step:{DMV}:')) == 1
    assert len(residency(f'flyover_doc:{DMV}:')) == 1
    assert not [b for b in app.button if b.key == 'fly_step_next']  # nothing left to reveal


def test_documents_to_bring_are_in_before_you_go_and_count_as_packed(live):  # noqa: F811
    app = signed_in_app(APP)
    for task in app.session_state['flyover_data']['workflow']:  # the first task with documents
        app = open_checklist(app, task['id'])
        if docs := [b for b in app.checkbox if b.key.startswith(f'flyover_doc:{task["id"]}:')]:
            break
    assert '#### Before you go' in values(app.markdown)
    assert docs and all(not b.value for b in docs)
    app.checkbox(key=docs[0].key).check().run()
    assert f'1 of {len(docs)} packed' in values(app.caption)


def test_ticking_every_step_offers_to_mark_the_task_done(live):  # noqa: F811
    app = open_checklist(signed_in_app(APP), SEVIS)
    assert not [b for b in app.button if b.key == 'fly_steps_done']
    tick_all(app, SEVIS)
    total = len([b for b in app.checkbox if b.key.startswith((f'flyover_step:{SEVIS}:',
                                                              f'flyover_doc:{SEVIS}:'))])
    assert any(v.startswith(f'{total} of {total} steps ticked') for v in values(app.caption))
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
