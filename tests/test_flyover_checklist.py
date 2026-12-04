"""Flyover's "Before you go" preview and Checklist tab (guide pages 3–4).

Pure checks of flyover_checklist.py, then the real page against the real API in process
(test_live_api's Bridge). Only synthetic profiles; no network, no model, no email.
"""

from html import escape
from pathlib import Path

import pytest
import requests
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest
from test_flyover_app import (
    can_change,
    choose,
    open_checklist,
    set_waiting,
    signed_in_app,
)
from test_live_api import KEY, Bridge
from test_streamlit import values

from student_workflow.api import app as api_app
from student_workflow.flyover_checklist import (
    document_groups,
    fact_sources,
    phone_link,
    task_actions,
)
from student_workflow.flyover_scenario import DEMO_PROFILE
from student_workflow.flyover_ui import (
    _office_link,
    _source_rows,
    source_label,
)

APP = Path(__file__).resolve().parents[1] / 'app/flyover_app.py'
DMV, RESIDENCY, CHECKIN, FEE = ('task_dmv_id', 'task_proof_of_residency', 'task_school_checkin',
                                'task_crc_fee_payment')


@pytest.fixture
def live(monkeypatch):
    for name, value in {'USE_MOCK': 'false', 'RATE_LIMIT': '1000/minute', 'API_KEY': KEY,
                        'API_URL': 'http://localhost:8000'}.items():
        monkeypatch.setenv(name, value)
    bridge = Bridge()
    monkeypatch.setattr(requests, 'get', bridge.get)
    monkeypatch.setattr(requests, 'post', bridge.post)
    return bridge


def workflow(live, **changes) -> dict[str, dict]:
    """The demo student's tasks from the real API, by ID (changes = another profile)."""
    profile = {**DEMO_PROFILE, **changes}
    reply = TestClient(api_app).post('/workflow', headers={'X-API-Key': KEY},
                                     json={'student_profile': profile, 'as_of': '2026-08-14'})
    return {task['id']: task for task in reply.json()['workflow']}


def _task(task_id, documents=(), prerequisites=(), title=None):
    return {'id': task_id, 'title': title or task_id, 'status': 'Ready',
            'prerequisites': list(prerequisites),
            'before_you_go': {'required_documents': list(documents)}}


# ---- Pure helpers ----

def test_groups_start_with_the_task_then_each_prerequisite():
    a = _task('a', ['Passport', 'Lease', 'Passport'], ['b', 'c'], title='REAL ID')
    b, c = _task('b', ['Lease', 'Bill'], title='Residency'), _task('c', title='Check-in')
    groups = document_groups(a, {'a': a, 'b': b, 'c': c})
    assert [g['task']['id'] for g in groups] == ['a', 'b', 'c']
    assert groups[0]['documents'] == ['Passport', 'Lease']  # deduplicated within the task
    # A shared document stays under both tasks, and says which other task needs it.
    assert groups[0]['shared'] == {'Lease': ['Residency']}
    assert groups[1]['shared'] == {'Lease': ['REAL ID']}
    assert groups[2]['documents'] == []


def test_a_fact_is_sourced_only_by_a_citation_matching_field_and_text():
    task = {'before_you_go': {'hours': 'Mon 9–5', 'citations': [
        {'field': 'hours', 'text': 'Mon 9–5', 'rule_id': 'r1', 'verification_status': 'verified'},
        {'field': 'hours', 'text': 'old words', 'rule_id': 'r2',
         'verification_status': 'verified'},
        {'field': 'fees', 'text': 'Mon 9–5', 'rule_id': 'r3', 'verification_status': 'verified'}]},
        'sources': [{'rule_id': 'r1', 'url': 'https://example.gov/hours',
                     'last_verified': '2026-11-12', 'verification_status': 'verified'}]}
    assert [s['rule_id'] for s in fact_sources(task, 'hours')] == ['r1']
    assert fact_sources(task, 'phone') is None


def test_a_cited_rule_missing_from_sources_keeps_its_state_without_a_url():
    task = {'before_you_go': {'fees': '$40', 'citations': [
        {'field': 'fees', 'text': '$40', 'rule_id': 'r9',
         'verification_status': 'needs_verification'}]}, 'sources': []}
    assert fact_sources(task, 'fees') == [{'rule_id': 'r9', 'url': None, 'last_verified': None,
                                           'verification_status': 'needs_verification'}]


@pytest.mark.parametrize(('text', 'link'), [('(916) 691-7411', 'tel:+19166917411'),
                                            ('916.691.7411', 'tel:+19166917411'),
                                            ('DMV 1-800-777-0133, TTY 1-800-368-4327', None),
                                            (None, None)])
def test_only_a_single_phone_number_becomes_a_call_link(text, link):
    assert phone_link(text) == link


def test_an_unsafe_official_url_is_never_an_action():
    task = {'before_you_go': {'official_url': 'javascript:alert(1)'}, 'sources': []}
    assert task_actions(task) == []


def test_unsafe_or_missing_office_urls_render_as_plain_text():
    for url in ('javascript:alert(1)', None):
        html = _office_link({'name': 'Office <A>', 'source_url': url})
        assert html == '<span class="fly-office-src">View Office &lt;A&gt; hours source</span>'


def test_source_rows_keep_verified_dates_and_say_when_to_confirm():
    html = _source_rows([
        {'rule_id': 'a', 'url': 'https://crc.losrios.edu/fees', 'last_verified': '2026-11-12',
         'verification_status': 'verified'},
        {'rule_id': 'b', 'url': 'javascript:alert(1)', 'last_verified': None,
         'verification_status': 'needs_verification'}])
    assert 'fly-source-tag' in html and 'https://crc.losrios.edu/fees' in html
    assert 'javascript:' not in html and 'verified' not in html.lower()
    assert _source_rows([]) == ''


def test_source_rows_label_unverified_pages_with_their_oldest_date():
    page = 'https://www.dmv.ca.gov/portal/real-id/'
    html = _source_rows([
        {'rule_id': 'dmv#1', 'url': page, 'last_verified': '2026-12-02',
         'verification_status': 'needs_verification'},
        {'rule_id': 'dmv#2', 'url': page, 'last_verified': '2026-11-30',
         'verification_status': 'needs_verification'}])
    assert html.count('fly-source-tag') == 1  # two chunks of one page: one link
    assert 'Not verified' in html and 'Last checked 2026-11-30' in html


# ---- Actions from the real API data ----

def test_actions_are_named_for_their_real_destinations(live):
    tasks = workflow(live)
    dmv = task_actions(tasks[DMV], source_label)
    assert (dmv[0]['label'], dmv[0]['url']) == ('Schedule a DMV visit',
                                                'https://www.dmv.ca.gov/portal/appointments/')
    assert dmv[1]['label'] == 'Open California DMV · REAL ID checklist'  # its official_url
    residency = task_actions(tasks[RESIDENCY], source_label)
    assert residency[0]['label'] == 'Open the REAL ID document checklist'
    assert 'preparation for the DMV visit' in residency[0]['note']
    checkin = task_actions(tasks[CHECKIN], source_label)
    assert (checkin[0]['label'], checkin[0]['url']) == ('Call to schedule: (916) 691-7411',
                                                        'tel:+19166917411')
    assert checkin[1]['url'].startswith('https://crc.losrios.edu/')
    fee = task_actions(tasks[FEE], source_label)
    assert fee[0]['label'] == 'Open CRC fee payment instructions'


def test_crc_actions_never_reach_another_schools_student(live):
    tasks = workflow(live, school_id=None, institution='School not listed')
    assert FEE not in tasks
    assert task_actions(tasks[CHECKIN], source_label) == []
    links = [a['url'] for task in tasks.values() for a in task_actions(task, source_label)]
    assert links and not any('losrios' in url or url.startswith('tel:') for url in links)


# ---- The page ----

def html(app: AppTest) -> str:
    return ' '.join(str(v) for v in values(app.get('html')))


def test_preview_groups_real_id_then_its_residency_prerequisite(live):
    app = choose(signed_in_app(APP), DMV)  # the open stop on the route opens the preview
    app.button(key=f'fly_pre:{DMV}').click().run()
    page = html(app)
    selected = page.index('<span class="fly-group-kind">Selected step</span>')
    needs = page.index('<span class="fly-group-kind">Needs first</span>')
    assert selected < needs
    assert 'Apply for a California REAL ID card' in page[selected:needs]
    assert 'Gather residency evidence for California REAL ID' in page[needs:]
    assert 'Bring two different printed California address documents' in page[selected:needs]
    assert 'Schedule a DMV visit' in [b.label for b in app.get('link_button')]
    assert any('California DMV, Sacramento (Broadway)' in value and 'fly-source-tag' in value
               for value in values(app.markdown))
    # AppTest reruns the whole app for a dialog's button, so reopen the dialog first.
    app.session_state['flyover_prereq_open'] = DMV
    app.button(key='flyover_prereq_full').click().run()
    assert (app.session_state['flyover_page'], app.session_state['flyover_detail']) == (
        'checklist', DMV)


def test_a_ticked_step_stays_with_its_task_across_switches(live):
    app = open_checklist(signed_in_app(APP), DMV)
    box = next(b for b in app.checkbox if b.key.startswith(f'flyover_step:{DMV}:'))
    box.check().run()
    app = open_checklist(app, RESIDENCY)
    assert not any(b.key.startswith(f'flyover_step:{DMV}:') for b in app.checkbox)
    app = open_checklist(app, DMV)
    assert app.checkbox(key=box.key).value is True
    assert any(app.session_state['steps_done'][DMV].values())  # inventory, not progress
    assert not any(app.session_state['steps_done'].get(RESIDENCY, {}).values())


def test_status_beside_the_title_saves_through_the_api_and_keeps_the_task(live):
    app = open_checklist(signed_in_app(APP), RESIDENCY)
    set_waiting(app, widget='flyover_checklist_status')
    assert not app.exception
    task = next(t for t in app.session_state['flyover_data']['workflow'] if t['id'] == RESIDENCY)
    assert task['status'] == 'In Progress'
    assert app.session_state['flyover_page'] == 'checklist'
    assert app.session_state['flyover_detail'] == RESIDENCY
    assert ('/workflow', '2026-08-14') == (live.posts()[-1][0], live.posts()[-1][1]['as_of'])


def test_a_blocked_task_cannot_change_status_here(live):
    app = open_checklist(signed_in_app(APP), DMV)
    assert not can_change(app, 'flyover_checklist_status')


# ---- The task guide (T1): the one step list ----

def guide_of(app: AppTest, task_id: str) -> list[dict]:
    task = next(t for t in app.session_state['flyover_data']['workflow'] if t['id'] == task_id)
    return task['guide']['steps']


def step_boxes(app: AppTest, task_id: str) -> list:
    return [b for b in app.checkbox if b.key.startswith(f'flyover_step:{task_id}:')]


def details(app: AppTest) -> list[str]:
    """The guide detail blocks on the page (only cards not yet ticked show one)."""
    return [v for v in values(app.get('html')) if '<div class="fly-guide-step">' in v]


def test_done_next_step_moves_the_guide_on(live):
    # PR #77 review (P1): the guide is the step list, so "Done · next step" moves it.
    app = open_checklist(signed_in_app(APP), DMV)
    steps = guide_of(app, DMV)
    boxes = step_boxes(app, DMV)
    assert len(boxes) == 1 and boxes[0].label.startswith(steps[0]['title'])
    assert f'0 of {len(steps)} steps done for this task' in html(app)
    app.button(key='fly_step_next').click().run()
    boxes = step_boxes(app, DMV)
    assert [b.value for b in boxes] == [True, False]
    assert boxes[1].label.startswith(steps[1]['title'])
    assert f'1 of {len(steps)} steps done for this task' in html(app)
    # Only the current card carries its detail; the ticked one stays short.
    assert [escape(steps[1]['instructions']) in block for block in details(app)] == [True]


def test_a_student_can_walk_the_real_id_guide_to_the_dmv_visit(live):
    # Plan T1 "done when": REAL ID from "no documents" to "at the DMV" on this one page.
    app = open_checklist(signed_in_app(APP), DMV)
    steps = guide_of(app, DMV)
    while [b for b in app.button if b.key == 'fly_step_next']:
        app.button(key='fly_step_next').click().run()
    labels = [b.label for b in step_boxes(app, DMV)]
    assert len(labels) == len(steps) > 3
    assert all(label.startswith(step['title']) for label, step in zip(labels, steps))
    assert 'How to do it' not in ' '.join(values(app.markdown))  # no second list


def test_the_current_card_explains_its_document_and_what_comes_next(live):
    app = open_checklist(signed_in_app(APP), DMV)
    steps = guide_of(app, DMV)
    while not steps[len(step_boxes(app, DMV)) - 1].get('document'):
        app.button(key='fly_step_next').click().run()  # to the first step naming a document
    step = steps[len(step_boxes(app, DMV)) - 1]
    assert [e.label for e in app.expander].count('What is this document?') == 1
    assert escape(step['document']['meaning']) in html(app)
    assert f'<strong>Next step:</strong> {escape(step["next_step"])}' in html(app)


def test_only_unverified_guide_steps_say_not_verified(live):
    # One verified and one unverified step, set here, so the test doesn't depend on which
    # rules the team has verified so far. The first step's rule is verified with a
    # verification date but no check date, which a Rule allows: the badge must follow the
    # task's source, not last_checked.
    app = open_checklist(signed_in_app(APP), DMV)
    first, second = guide_of(app, DMV)[:2]
    assert first['rule_id'] != second['rule_id']
    first['last_checked'] = None
    task = next(t for t in app.session_state['flyover_data']['workflow'] if t['id'] == DMV)
    for source in task['sources']:
        if source['rule_id'] == first['rule_id']:
            source.update(verification_status='verified', last_verified='2026-11-12')
        elif source['rule_id'] == second['rule_id']:
            source.update(verification_status='needs_verification')
    app.run()
    assert 'Not verified' not in details(app)[0]
    app.button(key='fly_step_next').click().run()
    assert '<span class="fly-tag">Not verified</span>' in details(app)[0]


def test_the_current_card_shows_its_last_checked_date(live):
    app = open_checklist(signed_in_app(APP), DMV)
    step = guide_of(app, DMV)[0]
    assert step['last_checked']
    assert f'Last checked {step["last_checked"]}' in details(app)[0]


def test_a_translated_page_says_the_guide_is_in_english(live):
    # Locale plan: label the English fallback instead of mixing silently.
    app = signed_in_app(APP)
    app.session_state['flyover_lang'] = 'es'
    app = open_checklist(app, DMV)
    assert 'These steps are in English for now.' not in values(app.caption)  # translated
    assert any('inglés' in c for c in values(app.caption))
