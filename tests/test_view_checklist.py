"""View Checklist redesign (STU-D08-FE): the task header (Task N of M, a bar per task, the
note that the steps finish one task), steps one at a time, the office search and the clouds.

Pure helpers first (flyover_checklist.py), then the real page against the real API in
process. Statuses always come from the API; nothing here changes one on its own."""

from datetime import date, time

from test_flyover_app import (  # noqa: F401
    APP,
    live,
    open_checklist,
    route,
    shown_status,
    signed_in_app,
)
from test_streamlit import values

from student_workflow.flyover_art import clouds_html
from student_workflow.flyover_checklist import (
    booking_link,
    booking_state,
    next_unfinished,
    other_open_tasks,
    revealed_steps,
    route_dates,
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


# ---- Route calendar and booking from Flyover ----

ROUTE_TASKS = [
    {'id': 'fee', 'status': 'Ready', 'due': {'due_on': '2026-08-14'},
     'offices': [{'office_id': 'crc', 'name': 'CRC Business Services',
                  'closures': [{'date': '2026-09-07', 'note': 'Labor Day'}]}]},
    {'id': 'dmv', 'status': 'Blocked',
     'offices': [{'office_id': 'dmv1', 'name': 'DMV South',
                  'closures': [{'date': '2026-09-07', 'note': 'Labor Day'}]}]},
    {'id': 'done', 'status': 'Completed', 'due': {'due_on': '2026-08-20'},
     'offices': [{'office_id': 'old', 'name': 'Old office',
                  'closures': [{'date': '2026-11-26', 'note': 'Thanksgiving'}]}]},
    {'id': 'skip', 'status': 'Ready', 'skipped': True, 'due': {'due_on': '2026-08-21'}},
]


def test_route_dates_holds_appointments_deadlines_and_closures_you_need():
    dated = route_dates(ROUTE_TASKS, {'dmv': {'date': '2026-08-25', 'time': '09:30', 'office_id': 'dmv1'},
                                      'done': {'date': '2026-08-26', 'time': None}})
    assert dated['2026-08-25'] == [{'kind': 'appointment', 'task_id': 'dmv', 'time': '09:30',
                                    'office_id': 'dmv1'}]
    assert dated['2026-08-14'] == [{'kind': 'due', 'task_id': 'fee'}]
    labor = dated['2026-09-07'][0]
    assert labor['kind'] == 'closed' and labor['notes'] == ['Labor Day']
    assert sorted(labor['offices']) == ['CRC Business Services', 'DMV South']
    # Finished and skipped tasks add nothing, not even their office's closures.
    assert not {'2026-08-20', '2026-08-21', '2026-08-26', '2026-11-26'} & set(dated)


def test_booking_links_only_come_from_what_the_api_sent():
    office = {'source_url': 'https://www.dmv.ca.gov/portal/field-office/sacramento-south/'}
    dmv = {'sources': [{'rule_id': 'rule_dmv_real_id_booking', 'url': 'https://www.dmv.ca.gov/portal/appointments/'}]}
    assert booking_link(dmv, office) == {'kind': 'web', 'url': 'https://www.dmv.ca.gov/portal/appointments/'}
    phone = {'before_you_go': {'phone': '(916) 691-7411', 'citations': [
        {'field': 'phone', 'rule_id': 'r1'}, {'field': 'appointment_rules', 'rule_id': 'r1'}]}}
    assert booking_link(phone, office)['kind'] == 'phone'
    assert booking_link({}, office) == {'kind': 'page', 'url': office['source_url']}
    assert booking_link({}, {'source_url': 'javascript:alert(1)'}) is None


def test_booking_fills_in_the_office_and_day_but_never_the_time():
    assert booking_state('dmv', 'dmv1', '2026-08-25') == {
        ('appointments', 'dmv'): {'date': '2026-08-25', 'time': None, 'office_id': 'dmv1'},
        ('fly_booking', 'dmv'): True}


def test_the_route_opens_on_list_and_switches_to_your_dates(live):  # noqa: F811
    app = signed_in_app(APP)
    view = next(g for g in app.get('button_group') if g.key == 'fly_route_view')
    assert view.value == 'list' and [b for b in app.button if b.key == 'flyover_checklist']
    view.set_value('calendar').run()
    assert any(b.key.startswith('fly_rc_pick:') for b in app.button)
    html = ' '.join(str(e.value) for e in app.get('html'))
    assert 'This shows your own dates across every task.' in html


def test_a_booked_day_shows_on_the_route_calendar_and_links_back(live):  # noqa: F811
    app = open_checklist(signed_in_app(APP), DMV)
    # What "Book at …" does (AppTest can't click a link button): this office, this day.
    for (store, key), value in booking_state(DMV, 'dmv_sacramento_south', '2026-08-25').items():
        app.session_state[store] = {**app.session_state.get(store, {}), key: value}
    app.run()
    assert any(v.startswith('Booked it?') for v in values(app.info))
    assert '**Office:** California DMV, Sacramento South' in values(app.markdown)
    app.date_input(key=f'fly_appt_day:{DMV}').set_value(date(2026, 8, 25)).run()
    app.time_input(key=f'fly_appt_time:{DMV}').set_value(time(9, 30)).run()
    assert app.session_state['appointments'][DMV] == {'date': '2026-08-25', 'time': '09:30',
                                                      'office_id': 'dmv_sacramento_south'}
    assert not any(v.startswith('Booked it?') for v in values(app.info))  # time added: done
    app.button(key=f'fly_appt_route:{DMV}').click().run()
    assert app.session_state['flyover_page'] == 'workflow'
    assert app.session_state['fly_route_view'] == 'calendar'
    assert app.session_state['fly_route_day'] == '2026-08-25'
    app.button(key='fly_rc_pick:2026-08-25').click().run()
    assert [b for b in app.button if b.key.startswith('fly_rc_open:') and b.key.endswith(DMV)]


def test_checklist_breadcrumb_and_footer_follow_the_same_route(live):  # noqa: F811
    app = signed_in_app(APP)
    order = route(app)
    app = open_checklist(app, DMV)
    tasks = app.session_state['flyover_data']['workflow']
    index = next(n for n, task in enumerate(tasks) if task['id'] == DMV)
    html = ' '.join(str(e.value) for e in app.get('html'))
    assert 'aria-label="Breadcrumb"' in html
    assert f'{index + 1} / {len(tasks)}' in html
    previous = order[order.index(DMV) - 1]
    app.button(key='fly_cl_crumb_prev').click().run()
    assert app.session_state['flyover_detail'] == previous
    app.button(key='fly_cl_crumb_next').click().run()
    assert app.session_state['flyover_detail'] == DMV
    app.button(key='fly_cl_prev').click().run()
    assert app.session_state['flyover_detail'] == previous


def test_secondary_contact_and_reminder_controls_are_grouped(live):  # noqa: F811
    app = open_checklist(signed_in_app(APP), DMV)
    panels = {panel.label: panel for panel in app.expander}
    assert 'Contact the office' in panels
    assert 'Email me a reminder' in panels
    assert any(b.key == 'fly_cl_handoff' for b in panels['Contact the office'].button)
    assert any(b.key == f'fly_rem_ok:{DMV}' for b in panels['Email me a reminder'].checkbox)
    assert app.text_input(key=f'fly_office_search:{DMV}')
    assert not any(b.key.startswith('fly_cal_pick:')
                   for b in panels['Contact the office'].button)


def test_step_heading_updates_on_the_same_checkbox_rerun(live):  # noqa: F811
    app = open_checklist(signed_in_app(APP), DMV)
    step = next(b for b in app.checkbox if b.key.startswith(f'flyover_step:{DMV}:'))
    step.check().run()
    html = ' '.join(str(e.value) for e in app.get('html'))
    count = len(next(t for t in app.session_state['flyover_data']['workflow']
                     if t['id'] == DMV)['steps'])
    assert f'1 of {count} steps done for this task' in html
    assert not app.exception


def test_step_card_uses_the_matching_guide_title_and_check_date(live):  # noqa: F811
    from html import escape

    app = open_checklist(signed_in_app(APP), DMV)
    task = next(t for t in app.session_state['flyover_data']['workflow'] if t['id'] == DMV)
    first_rule = next(b.key.rsplit(':', 1)[1] for b in app.checkbox
                      if b.key.startswith(f'flyover_step:{DMV}:'))
    rule = next(s['rule_id'] for s in task['steps'] if s['id'] == first_rule)
    guide_step = next(s for s in task['guide']['steps'] if s['rule_id'] == rule)
    html = ' '.join(str(e.value) for e in app.get('html'))
    assert escape(guide_step['title']) in html
    assert f'Last checked: {guide_step["last_checked"]}' in values(app.caption)
