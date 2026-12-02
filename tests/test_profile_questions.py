"""Profile questions that choose steps and deadlines: program start date, new or transfer,
an on-campus job (the SSN step) and what the student needs from DMV.

Unanswered questions keep the workflow every student saw before these questions existed.
"""

import json
from datetime import date

import pytest
from pydantic import ValidationError
from test_flyover_app import edit_profile
from test_flyover_signin import first_screen, live  # noqa: F401  (live is a fixture)
from test_streamlit import values

from student_workflow.config import rules_path
from student_workflow.contract import StudentProfile
from student_workflow.engine import resolve
from student_workflow.flyover_state import due_note
from student_workflow.rules import AppliesIf, RulesFile, load_rules

CHECKIN, SSN = 'task_school_checkin', 'task_ssn_application'
ID_CARD, LICENSE, SEVIS = 'task_dmv_id', 'task_dmv_driver_license', 'task_confirm_sevis_active'
AS_OF = date(2026, 8, 14)


def workflow(has_ssn=False, **answers):
    profile = StudentProfile(student_id='t', institution='Cosumnes River College', visa_type='F-1',
                             arrival_date=date(2026, 8, 11), has_ssn=has_ssn, school_id='crc',
                             **answers)
    return {task.id: task for task in resolve(load_rules(), profile, AS_OF).workflow}


def test_unanswered_questions_keep_the_original_steps():
    tasks = workflow()
    assert {ID_CARD, SEVIS} <= set(tasks) and not {SSN, LICENSE} & set(tasks)


@pytest.mark.parametrize(('has_ssn', 'job', 'shown'), [
    (False, True, True), (False, False, False), (False, None, False), (True, True, False)])
def test_the_ssn_step_needs_an_on_campus_job_and_no_ssn(has_ssn, job, shown):
    assert (SSN in workflow(has_ssn=has_ssn, has_campus_job=job)) is shown


def test_the_ssn_step_waits_for_check_in_and_cites_ssa():
    ssn = workflow(has_campus_job=True)[SSN]
    assert ssn.status == 'Blocked' and ssn.missing_prerequisites == [CHECKIN]
    assert all(s.url.startswith('https://www.ssa.gov/') for s in ssn.sources)
    assert any('48 hours' in w for w in ssn.before_you_go.warnings)


def test_a_drivers_license_replaces_the_id_card_steps():
    tasks = workflow(dmv_goal='driver_license')
    assert LICENSE in tasks and ID_CARD not in tasks
    assert tasks[LICENSE].prerequisites == [SEVIS]
    # DHS suggests waiting 10 days after arrival: August 11 + 10 = August 21.
    assert [b.unlocks_on for b in tasks[LICENSE].blockers] == [date(2026, 8, 21)]


def test_an_id_card_needs_no_sevis_confirmation_step():
    tasks = workflow(dmv_goal='id_card')
    assert ID_CARD in tasks and not {LICENSE, SEVIS} & set(tasks)


def test_a_new_student_reports_by_the_program_start_date():
    due = workflow(program_start_date=date(2026, 8, 20))[CHECKIN].due
    assert (due.due_on, due.rule_id, due.past_due) == (
        date(2026, 8, 20), 'rule_f1_initial_report_by_program_start', False)


def test_a_transfer_student_has_15_days_after_the_program_start_date():
    tasks = workflow(program_start_date=date(2026, 8, 20), student_type='transfer')
    due = tasks[CHECKIN].due
    assert (due.due_on, due.rule_id) == (date(2026, 9, 4), 'rule_f1_transfer_report_within_15_days')
    assert 'rule_f1_initial_report_by_program_start' not in {
        s.rule_id for s in tasks[CHECKIN].sources}


def test_without_a_program_start_date_the_check_in_deadline_is_never_guessed():
    task = workflow()[CHECKIN].model_dump(mode='json')
    assert task['due']['needs'] == 'program_start_date' and task['due']['due_on'] is None
    assert due_note(task, AS_OF.isoformat())[1].startswith('Add the program start date')


def test_a_program_start_deadline_takes_no_cutoff():
    raw = json.loads(rules_path().read_text(encoding='utf-8'))
    rule = next(r for r in raw['rules']
                if r['rule_id'] == 'rule_f1_transfer_report_within_15_days')
    rule['deadline']['cutoff'] = '2026-08-01'
    with pytest.raises(ValidationError, match='takes no cutoff'):
        RulesFile.model_validate(raw)


def test_applies_if_rejects_an_unknown_question():
    with pytest.raises(ValidationError):
        AppliesIf.model_validate({'favorite_color': ['blue']})


# ---- The form: the new questions are on step 1, and the answers reach the profile ----

def test_step_one_asks_the_new_questions(live):  # noqa: F811
    app = first_screen()
    keys = {w.key for w in [*app.date_input, *app.radio, *app.selectbox]}
    assert {'flyover_signin_program_start', 'flyover_signin_student_type',
            'flyover_signin_campus_job', 'flyover_signin_dmv_goal'} <= keys


def test_the_new_answers_reach_the_workflow(live):  # noqa: F811
    app = first_screen()
    app.text_input(key='flyover_signin_email').input('student@example.com')
    app.date_input(key='flyover_signin_program_start').set_value(date(2026, 8, 20))
    app.radio(key='flyover_signin_student_type').set_value('transfer')
    app.radio(key='flyover_signin_campus_job').set_value('Yes')
    app.selectbox(key='flyover_signin_dmv_goal').select('driver_license')
    next(b for b in app.button if b.label == 'Next').click().run()
    assert any('transferring from a u.s. school' in v for v in values(app.caption))
    next(b for b in app.button if b.label == 'Start with my details').click().run()
    assert not app.exception
    data = app.session_state['flyover_data']
    profile = data['student_profile']
    assert (profile['program_start_date'], profile['student_type'], profile['has_campus_job'],
            profile['dmv_goal']) == ('2026-08-20', 'transfer', True, 'driver_license')
    ids = [task['id'] for task in data['workflow']]
    assert SSN in ids and LICENSE in ids and ID_CARD not in ids
    # Profile setup's step 1 opens with the same answers.
    edit_profile(app)
    assert app.radio(key='flyover_student_type').value == 'transfer'
    assert app.selectbox(key='flyover_dmv_goal').value == 'driver_license'
