"""Skipping Recommended and Optional steps (profile.skipped_tasks).

A skipped step stays in the workflow, marked skipped, so it can be added back; progress does
not count it. Required steps, and steps another unfinished step needs, cannot be skipped.
"""

import re
from datetime import date

import pytest
from test_flyover_app import (  # noqa: F401
    APP,
    DMV,
    RESIDENCY,
    choose,
    live,
    route_groups,
    signed_in_app,
)
from test_streamlit import values

from student_workflow.contract import StudentProfile
from student_workflow.engine import resolve
from student_workflow.rules import load_rules

BANK, CHECKIN = 'task_bank_account', 'task_school_checkin'


def workflow(**fields):
    profile = StudentProfile(student_id='t', institution='Cosumnes River College', visa_type='F-1',
                             arrival_date=date(2026, 8, 11), has_ssn=False, school_id='crc',
                             **fields)
    return {task.id: task for task in resolve(load_rules(), profile, date(2026, 8, 14)).workflow}


def test_a_skipped_step_stays_in_the_workflow_marked_skipped():
    tasks = workflow(skipped_tasks=[BANK])
    assert tasks[BANK].skipped is True and tasks[BANK].status == 'Ready'
    assert not any(task.skipped for task_id, task in tasks.items() if task_id != BANK)


@pytest.mark.parametrize(('fields', 'message'), [
    ({'skipped_tasks': [CHECKIN]}, 'Required tasks cannot be skipped'),
    ({'skipped_tasks': [RESIDENCY]}, 'cannot be skipped while'),  # REAL ID still needs it
    ({'skipped_tasks': [BANK], 'completed_tasks': [BANK]}, 'both skipped and completed'),
    ({'skipped_tasks': [BANK, BANK]}, 'more than once'),
    ({'skipped_tasks': ['task_not_real']}, 'unknown task ids'),
])
def test_impossible_skips_are_refused(fields, message):
    with pytest.raises(ValueError, match=message):
        workflow(**fields)


def test_a_prerequisite_can_be_skipped_with_the_step_that_needs_it():
    tasks = workflow(skipped_tasks=[DMV, RESIDENCY])
    assert tasks[DMV].skipped and tasks[RESIDENCY].skipped


# ---- The page ----

def meter(app) -> str:
    page = ' '.join(str(e.value) for e in app.get('html'))
    return re.search(r'<b>(\d+ of \d+ steps complete · \d+ still ahead)</b>', page).group(1)


def test_skip_moves_a_step_to_the_bottom_and_out_of_progress(live):  # noqa: F811
    app = choose(signed_in_app(APP), BANK)
    assert meter(app) == '0 of 8 steps complete · 8 still ahead'
    app.button(key='flyover_skip').click().run()
    assert not app.exception
    assert route_groups(app)[-1] == (BANK, 'skipped')
    assert meter(app) == '0 of 7 steps complete · 7 still ahead'
    assert app.session_state['flyover_detail'] != BANK  # the next step to do is open
    assert 'Not counted in your progress' in ' '.join(str(e.value) for e in app.get('html'))
    path, body = live.posts()[-1]
    assert path == '/workflow' and body['student_profile']['skipped_tasks'] == [BANK]
    # Add it back: it returns to the route ahead, and progress counts it again.
    app.button(key=f'fly_unskip:{BANK}').click().run()
    assert dict(route_groups(app))[BANK] == 'ahead'
    assert meter(app) == '0 of 8 steps complete · 8 still ahead'


def test_required_steps_have_no_skip_button(live):  # noqa: F811
    app = choose(signed_in_app(APP), CHECKIN)
    assert not [b for b in app.button if b.key == 'flyover_skip']


def test_a_step_another_one_needs_explains_why_it_cannot_be_skipped(live):  # noqa: F811
    app = choose(signed_in_app(APP), RESIDENCY)
    button = app.button(key='flyover_skip')
    assert button.disabled and 'needs this step' in button.help


def test_generating_a_new_profile_clears_skipped_steps(live):  # noqa: F811
    from test_flyover_app import profile_step_two
    app = choose(signed_in_app(APP), BANK)
    app.button(key='flyover_skip').click().run()
    profile_step_two(app)
    next(b for b in app.button if b.label == 'Generate workflow').click().run()
    assert not app.exception
    assert app.session_state['flyover_data']['student_profile']['skipped_tasks'] == []
    assert not [v for v in values(app.error)]
