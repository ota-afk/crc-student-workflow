"""View Checklist redesign (STU-D08-FE): the task header (Task N of M, a bar per task, the
note that the steps finish one task), steps one at a time, the office search and the clouds.

Pure helpers first (flyover_checklist.py), then the real page against the real API in
process. Statuses always come from the API; nothing here changes one on its own."""

from test_flyover_app import APP, live, open_checklist, shown_status, signed_in_app  # noqa: F401
from test_streamlit import values

from student_workflow.flyover_art import clouds_html
from student_workflow.flyover_checklist import (
    next_unfinished,
    other_open_tasks,
    revealed_steps,
    search_offices,
    task_number,
)

DMV, SEVIS = 'task_dmv_id', 'task_sevis_fee'
TASKS = [{'id': 'a', 'status': 'Completed'}, {'id': 'b', 'status': 'Ready'},
         {'id': 'c', 'status': 'Blocked'}, {'id': 'd', 'status': 'Ready', 'skipped': True},
         {'id': 'e', 'status': 'In Progress'}]
OFFICES = [{'name': 'California DMV, Sacramento South', 'address': '7775 La Mancha Way, Sacramento, CA 95823'},
           {'name': 'California DMV, Sacramento (Broadway)', 'address': '4700 Broadway, Sacramento, CA 95820'}]


def test_task_number_follows_the_workflows_own_order():
    assert task_number(TASKS, 'c') == (3, 5)
    assert task_number(TASKS, 'missing') == (0, 5)


def test_other_open_tasks_leaves_out_this_one_finished_and_skipped():
    assert other_open_tasks(TASKS, 'b') == 2  # c and e; a is done, d skipped
    assert other_open_tasks(TASKS, 'a') == 3


def test_next_unfinished_wraps_and_skips_done_and_skipped_tasks():
    by_id = {task['id']: task for task in TASKS}
    order = [task['id'] for task in TASKS]
    assert next_unfinished(order, by_id, 'c') == 'e'  # d is skipped
    assert next_unfinished(order, by_id, 'e') == 'b'  # wraps past a (done)
    assert next_unfinished(['a'], {'a': TASKS[0]}, 'a') is None


def test_revealed_steps_shows_the_finished_ones_plus_the_next():
    ids = ['s1', 's2', 's3']
    assert revealed_steps(ids, {}) == 1
    assert revealed_steps(ids, {'s1': True}) == 2
    assert revealed_steps(ids, {'s1': True, 's2': True, 's3': True}) == 3
    assert revealed_steps(ids, {'s3': True}) == 3  # ticked earlier further down: never hidden


def test_office_search_matches_name_address_and_zip_words():
    assert search_offices(OFFICES, '') == OFFICES
    assert [o['address'][:4] for o in search_offices(OFFICES, '95820')] == ['4700']
    assert len(search_offices(OFFICES, '  BROADWAY ')) == 1
    assert len(search_offices(OFFICES, 'sacramento south')) == 1
    assert search_offices(OFFICES, 'fresno') == []


def test_clouds_are_decorative_and_can_be_kept_still():
    html = clouds_html(True)
    assert 'aria-hidden="true"' in html and 'const STILL=true' in html
    assert 'prefers-reduced-motion' in html and 'const STILL=false' in clouds_html(False)


# ---- The page ----

def test_header_says_which_task_and_that_the_steps_finish_only_this_one(live):  # noqa: F811
    app = open_checklist(signed_in_app(APP), DMV)
    tasks = app.session_state['flyover_data']['workflow']
    number = [t['id'] for t in tasks].index(DMV) + 1
    html = ' '.join(str(e.value) for e in app.get('html'))
    assert f'Task {number} of {len(tasks)}' in html
    others = sum(1 for t in tasks if t['id'] != DMV and t['status'] != 'Completed'
                 and not t.get('skipped'))
    assert f'you’ll still have {others} other tasks on your checklist' in html


def test_a_bar_per_task_opens_that_task(live):  # noqa: F811
    app = open_checklist(signed_in_app(APP), DMV)
    tasks = app.session_state['flyover_data']['workflow']
    bars = [b for b in app.button if b.key.startswith('fly_bar_')]
    assert len(bars) == len(tasks)
    assert next(b for b in bars if '_cur_' in b.key).label.startswith(
        f'Task {[t["id"] for t in tasks].index(DMV) + 1}:')
    bars[0].click().run()
    assert app.session_state['flyover_detail'] == tasks[0]['id']


def test_finishing_the_steps_never_completes_the_task_by_itself(live):  # noqa: F811
    app = open_checklist(signed_in_app(APP), SEVIS)
    while [b for b in app.button if b.key == 'fly_step_next']:
        app.button(key='fly_step_next').click().run()
    assert shown_status(app, 'flyover_checklist_status') == 'Ready'
    app.button(key='fly_steps_done').click().run()
    assert shown_status(app, 'flyover_checklist_status') == 'Completed'
    app.button(key='fly_cl_next_open').click().run()  # then on to the next unfinished task
    assert app.session_state['flyover_detail'] != SEVIS


def test_the_office_search_narrows_the_calendar_to_matching_offices(live):  # noqa: F811
    app = open_checklist(signed_in_app(APP), DMV)
    search = app.text_input(key=f'fly_office_search:{DMV}')
    assert search.placeholder == 'Search for a location here: office name, city or ZIP'
    search.set_value('95820').run()
    assert '1 of 2 offices match.' in values(app.caption)
    assert any('4700 Broadway' in v for v in values(app.caption))
    app.text_input(key=f'fly_office_search:{DMV}').set_value('fresno').run()
    assert any(v.startswith('No office matches that.') for v in values(app.caption))
    assert not app.exception
