"""How the route shows status: the student's words, "Must do" only for Required steps, and
due dates as badges with a summary line (overdue / due in the next 7 days)."""

from datetime import date

from test_flyover_app import (  # noqa: F401  (live is a fixture)
    APP,
    can_change,
    choose,
    live,
    mark_done,
    set_waiting,
    shown_status,
    signed_in_app,
)
from test_flyover_signin import first_screen, sign_in

from student_workflow.flyover import STATUS_LABELS, _due_badge

FEE, BANK = 'task_crc_fee_payment', 'task_bank_account'


def page(app) -> str:
    return ' '.join(str(e.value) for e in app.get('html'))


def test_statuses_read_as_the_students_words():
    assert STATUS_LABELS == {'Ready': 'To do', 'In Progress': 'Waiting on office',
                             'Blocked': 'Locked', 'Completed': 'Done'}


def test_the_open_stop_has_one_row_of_buttons_and_a_waiting_label(live):  # noqa: F811
    app = choose(signed_in_app(APP), BANK)
    assert can_change(app) and shown_status(app) == 'Ready'
    assert 'fly-state' not in page(app).split('fly-gate-meta')[1].split('</div>')[0]  # no "To do"
    assert app.button(key='flyover_status:wait').label == 'Waiting on office'
    set_waiting(app)
    assert shown_status(app) == 'In Progress'
    # The demo's date is Aug 14, 2026: the label says when the waiting started.
    assert 'fly-state waiting">⏳ Waiting since Aug 14' in page(app)
    assert app.button(key='flyover_status:wait').label == 'Waiting · Undo'
    set_waiting(app, False)
    assert shown_status(app) == 'Ready' and 'Waiting since' not in page(app)
    mark_done(app)
    assert shown_status(app) == 'Completed' and app.button(key='flyover_status:reopen').label == 'Undo'
    assert 'fly-state done">✓ Done' in page(app)


def test_the_status_buttons_skip_and_view_checklist_share_one_row(live):  # noqa: F811
    app = choose(signed_in_app(APP), BANK)
    keys = [b.key for b in app.button]
    # View checklist leads (primary); Mark as done sits at the far right, as a secondary button.
    wanted = ['flyover_checklist', 'flyover_status:wait', 'flyover_skip', 'flyover_status:done']
    assert [k for k in keys if k in wanted] == wanted  # in this order, left to right
    assert app.button(key='flyover_checklist').proto.type == 'primary'
    assert app.button(key='flyover_status:done').proto.type == 'secondary'
    assert not any(t.key == 'flyover_status:waiting' for t in app.toggle)  # the old switch


def test_every_step_has_a_category_label(live):  # noqa: F811
    html = page(signed_in_app(APP))
    for category, label in (('school', 'School'), ('immigration', 'Immigration'),
                            ('dmv', 'DMV'), ('bank', 'Bank')):
        assert f'fly-cat {category}">{label}</span>' in html  # words only, no emoji
        assert f'flyover/route/{category}.webp' in html  # the place's 3D icon beside the step
    assert '<span class="hint">To do</span>' not in html  # To do needs no words


def test_a_step_already_waiting_shows_no_date():
    from student_workflow.flyover import _state_chip
    assert '⏳ Waiting on office' in _state_chip({'id': 'x', 'status': 'In Progress'})
    assert _state_chip({'id': 'x', 'status': 'Ready'}) == ''


def test_only_required_steps_say_must_do(live):  # noqa: F811
    html = page(signed_in_app(APP))
    assert html.count('gate-priority must">Must do') == 2  # check-in and tuition
    assert 'fly-soft">Optional' in html and 'fly-soft">Recommended' in html


def test_a_fee_due_today_gets_a_badge_and_the_summary_counts_it(live):  # noqa: F811
    # The demo enrolled August 13, so CRC tuition is due August 14: the demo's own date.
    app = signed_in_app(APP)
    assert 'fly-due soon">Due today' in page(app)
    assert '1 due in the next 7 days' in page(app)


def test_an_overdue_fee_is_flagged(live):  # noqa: F811
    app = sign_in(first_screen(), term='fall_2026', enrolled=date(2026, 7, 1))
    html = page(app)
    assert 'fly-due over">Overdue · was due Aug 7' in html and '1 overdue' in html


def test_a_completed_or_dateless_step_has_no_badge():
    task = {'status': 'Completed', 'due': {'due_on': '2026-08-14'}}
    assert _due_badge(task, '2026-08-14') == ''
    assert _due_badge({'status': 'Ready', 'due': None}, '2026-08-14') == ''
    later = {'status': 'Ready', 'due': {'due_on': '2026-09-04'}}
    assert 'Due Sep 4' in _due_badge(later, '2026-08-14')


def test_every_open_step_says_when_it_can_start_and_when_it_is_due(live):  # noqa: F811
    html = page(signed_in_app(APP))
    assert '▶ Start now</span><span class="sep">·</span><span class="fly-due soon">Due today' in html
    assert 'Due: add your I-20 program start date in Profile' in html  # check-in, no date yet
    assert 'due-none">No set deadline' in html
    assert '🔒 Start after “Gather residency evidence for California REAL ID”' in html


def test_start_text_comes_from_blockers_prerequisites_and_waits():
    from student_workflow.flyover import _start_text
    checkin = {'id': 'task_school_checkin', 'title': 'Report to school', 'status': 'Ready'}
    by_id = {'task_school_checkin': checkin}
    ssn = {'id': 'task_ssn_application', 'status': 'Blocked',
           'missing_prerequisites': ['task_school_checkin'],
           'sources': [{'rule_id': 'rule_ssa_f1_ssn_wait'}]}
    assert _start_text(ssn, by_id) == ('locked', '🔒 Start 2 days after “Report to school”')
    ready_ssn = {**ssn, 'status': 'Ready', 'missing_prerequisites': []}
    assert _start_text(ready_ssn, by_id) == ('now', 'Start 2 days after you report to school')
    license_ = {'id': 'task_dmv_driver_license', 'status': 'Blocked',
                'missing_prerequisites': ['task_school_checkin'],
                'blockers': [{'unlocks_on': '2026-08-21'}]}
    assert _start_text(license_, by_id) == ('locked', '🔒 Start Aug 21, after “Report to school”')
    assert _start_text({'id': 'x', 'status': 'Ready'}, by_id) == ('now', '▶ Start now')


def test_done_and_skipped_steps_have_no_time_line():
    from student_workflow.flyover import _when_line
    assert _when_line({'id': 'x', 'status': 'Completed'}, {}, '2026-08-14') == ''
    assert _when_line({'id': 'x', 'status': 'Ready', 'skipped': True}, {}, '2026-08-14') == ''


def test_the_world_map_sits_under_the_steps_and_the_globe_beside_them(live):  # noqa: F811
    html = page(signed_in_app(APP))
    # The title, meter and steps on the left; the globe in the right column; the map below.
    assert 'class="fly-globe"' in html and 'fly-appts-head' in html
    assert html.index('fly-route-title') < html.index('class="fly-meter"')
    assert html.index('class="fly-meter"') < html.index('fly-stop') < html.index('class="fly-world"')
    assert 'flight-map' not in html  # the old green banner is gone
