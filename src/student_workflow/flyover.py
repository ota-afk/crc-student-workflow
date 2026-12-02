"""Flyover: page 1 (profile + one-step workflow) and page 2 (readiness, take-off, Airshow)."""

import calendar
import html
import json
import os
import re
import uuid
from datetime import date, datetime, time, timedelta
from urllib.parse import quote, urlencode, urlsplit
from zoneinfo import ZoneInfo

import requests
import streamlit as st

from . import flyover_client as client
from . import handoff_ai
from .flyover_appointments import (
    DAYS,
    HOURS_NOT_CONFIRMED,
    NO_HOURS_NOTE,
    TIMEZONE_LABEL,
    appointment_check,
    clock,
    day_status,
    describe_windows,
    first_with_guidance,
    hours_summary,
    match_line,
    normalize_windows,
    notice_key,
    upcoming_closures,
    visit_hours,
)
from .flyover_art import ASSETS, banner, flight_map, flight_scene, logo, svg_asset
from .flyover_checklist import document_groups, phone_link, task_actions
from .flyover_scenario import (
    DEMO_PROFILE,
    SCENARIO_AS_OF,
    long_date,
    notice_html,
)
from .flyover_signin import (
    DMV_GOALS,
    ENROLLMENT_PRIORITIES,
    ENROLLMENT_TERMS,
    F1_ONLY,
    STUDENT_TYPES,
    VISA_TYPE,
    arrival_draft,
    arrival_fields,
    arrival_summary,
    enrollment_fields,
    entered,
    masked,
    profile_answers,
    render_signin,
    sign_out,
    step_label,
)
from .flyover_state import (
    active_task,
    due_note,
    map_piece_count,
    map_progress,
    task_queue,
)
from .flyover_tour import tour_script
from .frontend import safe_url
from .frontend_state import sync_profile_context

PILLS = {'Completed': ('done', '✓'), 'In Progress': ('progress', '◐'),
         'Blocked': ('blocked', '🔒'), 'Ready': ('ready', '○')}
# What the student reads for each API status. The API's names stay as they are.
STATUS_LABELS = {'Ready': 'To do', 'In Progress': 'Waiting on office', 'Blocked': 'Locked',
                 'Completed': 'Done'}
# The label beside each step, from the task's `category` (none = no label).
CATEGORIES = {'school': ('🏫', 'School'), 'immigration': ('🛂', 'Immigration'),
              'dmv': ('🚗', 'DMV'), 'bank': ('🏦', 'Bank'), 'ssn_work': ('💼', 'SSN & work')}
# {task id: ISO date} the day a step started waiting on an office, in this session only.
WAITING_KEY = 'flyover_waiting_since'
PROFESSIONALS = {
    'DMV clerk': ['Which documents do you accept as proof of California residency for a student?',
                  'Do my passport, I-20 and I-94 cover identity and lawful presence?',
                  'I don’t have an SSN. What do I bring instead?',
                  'Do I need an appointment, and what is the fee?'],
    'School DSO (international office)': [
        'Is my check-in complete, and is my SEVIS record Active?',
        'Can the school give me a letter that shows my local address?',
        'Which offices should I visit next, and in what order?',
        'Who do I contact if an office asks for something I don’t have?'],
    'Bank officer': ['Can I open an account without an SSN? What do you accept instead?',
                     'Which ID do you accept: passport, California ID, or both?',
                     'Are there student accounts without monthly fees?'],
    'Another office': ['Which requirements apply to my situation?',
                       'Which documents should I bring?',
                       'What are my next steps and deadlines?'],
}
VISIT_FACTS = [('How to book', 'appointment_rules'), ('Phone', 'phone'), ('Fees', 'fees'),
               ('Hours', 'hours')]
OTHER_OFFICE = 'Another office'  # the preset that asks for its own office name
# Airshow's voice: fixed lines chosen by code from what the API answered. The model never
# writes them, and they never replace or soften the cited answer that follows.
AIRSHOW_GREETING = ("Hi, I'm Airshow, your co-pilot for your first weeks. Ask me about the "
                    "step you're on, and I'll show you where the guidance comes from.")
AIRSHOW_INTROS = {
    'Blocked': "Holding short on this one: something has to happen first.",
    'Ready': "You're cleared for this one. Here's the flight plan.",
    'In Progress': "Holding pattern: you're waiting to hear back from an office.",
    'Completed': "Already landed. Nice work!",
    'referral': "That one's for your DSO. I stay out of immigration and work questions.",
    'other': "Let's try that another way.",
}
CHAT_LIMIT = 10  # questions kept in the dropdown's history for this session

# ---- Navigation (guide Part 1). Every page id maps to exactly one label; nothing is inferred.
DESTINATIONS = {
    'workflow': 'Workflow and readiness',
    'checklist': 'Checklist',
    'profile': 'Profile',
    'handoff': 'Office handoff',
    'updates': 'Updates and credits',
}
# Older page names (saved sessions, Replay tutorial) -> the destination they now mean.
PAGE_ALIASES = {'home': 'workflow', 'readiness': 'workflow', 'assistant': 'handoff',
                'alerts': 'workflow'}  # Alerts' notices now live on the route
# What POST /assistant hears as page_context (a display hint; see the contract).
PAGE_CONTEXT = {'workflow': 'journey', 'handoff': 'airshow'}  # every other page: 'readiness'
# Session-level state, never a widget key: the one task every page shows (flyover_detail).
TASK_KEY = 'flyover_detail'
CREDITS_URL = 'https://github.com/ota-afk/crc-student-workflow/blob/main/docs/credits.md'


def esc(value) -> str:
    return html.escape('' if value is None else str(value))


def destination(page: str | None) -> str:
    """The destination id for any page name; unknown names land on Workflow and readiness."""
    page = PAGE_ALIASES.get(page, page)
    return page if page in DESTINATIONS else 'workflow'


def go(page: str, task_id: str | None = None) -> None:
    """Navigate. With task_id, that task becomes the selected task on every page."""
    st.session_state['flyover_page'] = destination(page)
    st.session_state['flyover_scroll'] = 'top'
    if task_id:
        _select_task(task_id)
        st.session_state['flyover_quote'] = st.session_state.get('flyover_quote', -1) + 1


def _select_task(task_id: str) -> None:
    """Choose a task without leaving the page. Saves nothing and plays no animation."""
    st.session_state[TASK_KEY] = task_id
    st.session_state.pop('flyover_next_offer', None)  # the choice has been made
    st.session_state.pop('flyover_reopen_block', None)




def selected_task_id(tasks: list[dict]) -> str | None:
    """The student's chosen task; until they choose, the suggested one (active_task)."""
    if (chosen := st.session_state.get(TASK_KEY)) in {task['id'] for task in tasks}:
        return chosen
    if not tasks:
        return None
    suggestion = (active_task(tasks) or tasks[0])['id']
    st.session_state[TASK_KEY] = suggestion
    return suggestion




def _replay_tour() -> None:
    # The tour points at page 1's controls, so go there and send it again.
    st.session_state['flyover_tour_replay'] = True
    st.session_state['flyover_page'] = 'home'


@st.dialog('Flight settings')
def settings() -> None:
    st.html(notice_html())  # the dialog covers the page, so it carries the notice too
    st.caption('Make this space comfortable for you.')
    def keep_preference(widget: str, preference: str) -> None:
        st.session_state[preference] = st.session_state[widget]
    st.toggle('Reduce motion', key='flyover_motion_widget',
              value=st.session_state.get('flyover_reduce_motion', False),
              on_change=keep_preference, args=('flyover_motion_widget', 'flyover_reduce_motion'),
              help='Turn off fades, banner crossfades, departure-board flips, the flight and map transitions.')
    st.toggle('Pause travel banner', key='flyover_pause_widget',
              value=st.session_state.get('flyover_pause_banner', False),
              on_change=keep_preference, args=('flyover_pause_widget', 'flyover_pause_banner'))
    st.caption('Your profile and checklist stay in this browser session. Nothing is uploaded.')
    # The callback sets the flags (it runs however the dialog is redrawn); the rerun then
    # redraws the whole page, closing the dialog, so the tour can find page 1's controls.
    if st.button('Replay tutorial', key='flyover_tour_replay_btn', icon=':material/school:',
                 on_click=_replay_tour):
        st.rerun()
    account = st.session_state.get('flyover_account')
    st.caption('Signed in as ' + masked(account['email']) if account
               else 'Demo visitor · no account, nothing saved after you leave')
    if st.button('Your profile', key='flyover_settings_profile', icon=':material/badge:',
                 on_click=go, args=('profile',)):
        st.rerun()
    if st.button('Updates and credits', key='flyover_settings_updates', icon=':material/info:',
                 on_click=go, args=('updates',)):
        st.rerun()
    if st.button('Sign out' if account else 'Leave the demo', key='flyover_sign_out',
                 on_click=sign_out):
        st.rerun()
    if st.button('Done', key='flyover_settings_done', type='primary'):
        st.rerun()


def _header(page: str):
    """The sticky header. Returns the AI Help dropdown, filled once the workflow has loaded.

    Order: logo (back to the route), AI Help, Settings. Other pages are reached where they
    belong: a task from its route stop, the profile from the profile bar or Settings, the
    office handoff from a task, Updates and credits from Settings and the footer.
    """
    with st.container(key='flyover_header'):
        brand, ai, gear = st.columns([7.2, 1, 1], vertical_alignment='center')
        with brand, st.container(key='flyover_home_box'):
            st.image(logo(), width=185)
            # A see-through button over the logo (style.css), named for screen readers.
            st.button('Back to your route', key='flyover_home', on_click=go, args=('workflow',))
        with ai:
            # A dropdown anchored under the logo (not a page jump, not a modal). Its label is the
            # accessible name; CSS shows the AI Help logo in its place.
            panel = st.popover('AI Help', key='flyover_ai',
                               help='Ask Airshow about the step you are on')
        with gear:
            if st.button('Settings', icon=':material/settings:', key='flyover_settings',
                         help='Settings and motion preferences'):
                settings()
    return panel


def _chat_context(data: dict, page: str) -> tuple[str, str | None]:
    """(page_context, task_id) for the dropdown: the page it is opened on and the chosen task."""
    return PAGE_CONTEXT.get(page, 'readiness'), selected_task_id(data['workflow'])


def _context_key(data: dict, page_context: str, task_id: str | None) -> str:
    # Changes when the task, page, date or progress changes, so older answers can be labelled.
    return json.dumps([page_context, task_id, data['as_of'], data['student_profile']],
                      sort_keys=True)


def _send_chat(page_context: str, task_id: str | None) -> None:
    """Send callback: only record the question. The request runs during the redraw, so the
    question shows at once and a spinner can say Airshow is working (a callback can't draw)."""
    st.session_state.pop('flyover_chat_error', None)
    question = (st.session_state.get('flyover_question') or '').strip()
    if not question:
        return
    st.session_state['flyover_chat_pending'] = {'question': question,
                                                'page_context': page_context, 'task_id': task_id}
    st.session_state['flyover_question'] = ''  # put back below if the answer fails


def _ask_pending(data: dict, api_url: str) -> None:
    """Answer the recorded question, under a spinner, before the input box is drawn."""
    pending = st.session_state.pop('flyover_chat_pending', None)
    if pending is None:
        return
    st.markdown('**You:** ' + esc(pending['question']))
    try:
        with st.spinner('Airshow is checking your flight plan…'):
            answer = client.ask_airshow(api_url, data, pending['question'], pending['task_id'],
                                        pending['page_context'])
    except (requests.RequestException, ValueError) as error:
        st.session_state['flyover_chat_error'] = (
            'timeout' if isinstance(error, requests.Timeout) else 'failed')
        # The box isn't drawn yet this run, so the unsent question can go back into it.
        st.session_state['flyover_question'] = pending['question']
        return
    history = st.session_state.setdefault('flyover_popup_history', [])
    history.append({'question': pending['question'], **answer,
                    'context': _context_key(data, pending['page_context'], pending['task_id'])})
    del history[:-CHAT_LIMIT]  # bounded: a long session never grows without limit
    st.session_state['flyover_chat_answered'] = True  # the next lines draw it; no repeat


def airshow_intro(entry: dict) -> str:
    """Airshow's opening line for an answer, picked from what the API said (no model)."""
    if entry.get('contact'):
        return AIRSHOW_INTROS['referral']
    status = re.search(r'Task status: (Blocked|Ready|In Progress|Completed)\.', entry['answer'])
    return AIRSHOW_INTROS[status.group(1)] if status else AIRSHOW_INTROS['other']


def _chat_entry(entry: dict, current: str, *, show_question: bool = True) -> None:
    if show_question:
        st.markdown('**You:** ' + esc(entry['question']))
    if entry['context'] != current:
        st.caption('Earlier answer, before your latest progress or a different step.')
    st.markdown(f'**Airshow:** {airshow_intro(entry)}')
    st.markdown(entry['answer'])  # the API's cited answer, unchanged
    for number, step in enumerate(entry['steps'], 1):
        st.write(f'{number}. {step}')
    if entry['contact']:
        st.write('Who to contact: ' + entry['contact'])
    if entry['sources']:
        st.html(f'<div class="fly-sheet">{_source_rows(entry["sources"])}</div>')


def _clear_chat() -> None:
    # Only the chat: the handoff below has its own state and is never touched here.
    st.session_state.pop('flyover_popup_history', None)
    st.session_state.pop('flyover_chat_error', None)


def _chat(data: dict, api_url: str, page: str) -> None:
    """The AI Help dropdown: a live chat on POST /assistant, separate from the handoff."""
    page_context, task_id = _chat_context(data, page)
    titles = {task['id']: task['title'] for task in data['workflow']}
    current = _context_key(data, page_context, task_id)
    st.html(f'<img class="fly-chat-badge" src="{svg_asset("ai-help.svg")}" alt="">')
    st.caption(f'Asking about: {titles.get(task_id, "your workflow")} · '
               f'{DESTINATIONS[page]} · as of {long_date(data["as_of"])}')
    st.caption('Answers come from your workflow and our sources. Do not include your name, '
               'SSN or document numbers.')
    with st.container(key='fly_chat_log'):
        history = st.session_state.get('flyover_popup_history', [])
        if not history and 'flyover_chat_pending' not in st.session_state:
            st.markdown(f'**Airshow:** {AIRSHOW_GREETING}')
        for entry in history:
            _chat_entry(entry, current)
        # A just-sent question: shown at once, answered under the spinner, then drawn here.
        _ask_pending(data, api_url)
        if st.session_state.pop('flyover_chat_answered', False):
            _chat_entry(st.session_state['flyover_popup_history'][-1], current,
                        show_question=False)
    if (error := st.session_state.get('flyover_chat_error')) == 'timeout':
        st.error('Airshow took too long to answer. The service may be starting up: wait a '
                 'minute and send again. Your progress has been kept.')
    elif error:
        st.error('Airshow could not answer right now. Send again, or use your checklist and its '
                 'sources. Your progress has been kept.')
    with st.form('flyover_chat_form', border=False):
        # Several lines, so a longer question is easy to read back before sending.
        st.text_area('Your question', max_chars=500, key='flyover_question', height=110,
                     placeholder='For example: why is my California ID blocked?')
        st.form_submit_button('Send', type='primary', on_click=_send_chat,
                              args=(page_context, task_id))
    st.button('Clear conversation', key='flyover_chat_clear', on_click=_clear_chat,
              type='tertiary')


# True while the student edits their profile: the form shows and the route is hidden, so the
# route on screen always matches the answers it was built from.
EDITING_KEY = 'flyover_profile_editing'


def _start_editing() -> None:
    st.session_state[EDITING_KEY] = True
    st.session_state['flyover_page'] = 'workflow'
    for key in ('flyover_profile_draft', 'flyover_profile_saved'):
        st.session_state.pop(key, None)


def _stop_editing() -> None:
    for key in (EDITING_KEY, 'flyover_profile_draft', 'flyover_profile_saved'):
        st.session_state.pop(key, None)


def _profile_summary(profile: dict) -> str:
    """'Cosumnes River College · F-1 · New student · Arrives August 11, 2026'."""
    kind = {'new': 'New student', 'transfer': 'Transfer student'}.get(
        profile.get('student_type') or 'new')
    parts = [profile['institution'], profile['visa_type'], kind,
             'Arrives ' + long_date(profile['arrival_date'])]
    if profile.get('program_start_date'):
        parts.append('Program starts ' + long_date(profile['program_start_date']))
    return ' · '.join(parts)


def _profile(data: dict, api_url: str) -> None:
    profile = data['student_profile']
    if st.session_state.pop('flyover_clear_reset_confirmation', False):
        st.session_state['flyover_new_profile'] = False
    if not st.session_state.get(EDITING_KEY):
        with st.container(key='flyover_profile_bar'):
            text, action = st.columns([4, 1], vertical_alignment='center')
            with text:
                st.html('<div class="fly-profile-bar"><span class="label">Your profile</span>'
                        f'<span class="facts">{esc(_profile_summary(profile))}</span></div>')
            with action:
                st.button('Edit profile', key='flyover_profile_edit_open', icon=':material/edit:',
                          on_click=_start_editing)
                st.button('View profile', key='flyover_profile_view', icon=':material/badge:',
                          type='tertiary', on_click=go, args=('profile',))
        return
    with st.container(key='flyover_hero'):
        st.html(banner())
        left, _ = st.columns([.95, 1.25], gap='large')
        with left, st.container(key='flyover_profile'):
            st.html('<span class="fly-chip">Edit profile</span>')
            st.subheader('Profile setup')
            st.caption('Change your answers, then generate a new route. Your current route '
                       'stays as it is until you do.')
            if 'flyover_schools' not in st.session_state:
                try:
                    st.session_state['flyover_schools'] = client.fetch_schools(api_url)
                except (requests.RequestException, ValueError):
                    st.error('School search is unavailable. Your current workflow is unchanged.')
                    if st.button('Retry school directory', key='flyover_retry_schools'):
                        st.rerun()
                    return
            schools = {school['school_id']: school for school in st.session_state['flyover_schools']}
            school_ids = list(schools) + [None]
            selected = profile.get('school_id')
            default = school_ids.index(selected) if selected in school_ids else len(school_ids) - 1
            draft = st.session_state.get('flyover_profile_draft')
            if draft is None:
                _profile_step_one(profile, schools, school_ids, default)
            else:
                _profile_step_two(data, api_url, profile, schools, draft)
            st.caption('No names, document numbers or uploads. Your profile stays in this session.')
            st.button('Cancel and keep my route', key='flyover_profile_cancel', type='tertiary',
                      icon=':material/close:', on_click=_stop_editing)


def _profile_step_one(profile: dict, schools: dict, school_ids: list, default: int) -> None:
    """The questions every school shares. "Next" keeps them for the school's own step."""
    saved = st.session_state.get('flyover_profile_saved') or profile
    if 'school_id' in saved and saved['school_id'] in school_ids:
        default = school_ids.index(saved['school_id'])
    with st.form('flyover_profile_form', border=False):
        step_label(1, 'About your arrival')
        st.caption(F1_ONLY)
        school_id = st.selectbox('School', school_ids, index=default,
            format_func=lambda key: schools[key]['institution'] if key else 'My school is not listed',
            key='flyover_school')
        answers = arrival_fields('flyover', saved, profile['arrival_date'])
        submitted = st.form_submit_button('Next', type='primary', width='stretch',
                                          icon=':material/arrow_forward:')
    if submitted:
        if answers['arrival_date'] is None:
            st.warning('Choose your arrival date first.')
            return
        draft = {'school_id': school_id, 'visa_type': VISA_TYPE, **arrival_draft(answers)}
        st.session_state['flyover_profile_draft'] = st.session_state['flyover_profile_saved'] = draft
        st.rerun()


def _profile_step_two(data: dict, api_url: str, profile: dict, schools: dict, draft: dict) -> None:
    """The chosen school's enrollment questions, then generate the workflow."""
    school_id = draft['school_id']
    institution = schools[school_id]['institution'] if school_id in schools else 'School not listed'
    # The student's current answers carry over only when the school stays the same.
    defaults = profile if profile.get('school_id') == school_id else {}
    with st.form('flyover_profile_enrollment_form', border=False):
        step_label(2, 'School enrollment')
        arrival_summary(draft, institution)
        term, priority, enrolled = enrollment_fields('flyover', school_id, institution, defaults)
        has_progress = bool(profile.get('completed_tasks') or profile.get('awaiting_reply'))
        reset = st.checkbox('Start fresh and clear current progress', key='flyover_new_profile')
        back, generate = st.columns([1, 2])
        with back:
            went_back = st.form_submit_button('Back', width='stretch', icon=':material/arrow_back:')
        with generate:
            submitted = st.form_submit_button('Generate workflow', type='primary', width='stretch')
    if went_back:
        st.session_state.pop('flyover_profile_draft', None)
        st.rerun()
    if not submitted:
        return
    if has_progress and not reset:
        st.warning('Confirm “Start fresh” to apply a new profile. Your current progress has been kept.')
        return
    changes = {**profile_answers(draft), 'institution': institution,
               'enrollment_date': enrolled.isoformat() if enrolled else None,
               'enrollment_term': term, 'enrollment_priority': priority}
    try:
        # The spinner is the feedback; the page itself no longer dims.
        with st.spinner('Building your workflow…'):
            # The workflow's date (the scenario), never the API's today.
            result = client.generate_workflow(api_url, profile, changes, as_of=data['as_of'])
    except (requests.RequestException, ValueError):
        st.error('Could not generate your workflow. Your progress has been kept. Try again.')
        return
    st.session_state['flyover_data'] = result
    st.session_state['flyover_clear_reset_confirmation'] = True
    for key in (TASK_KEY, 'flyover_handoff',
                'flyover_map_done', 'flyover_celebrate', 'flyover_status_error',
                'flyover_email', 'flyover_resolve_error', 'flyover_popup_history',
                'flyover_chat_error', 'flyover_preferences',
                'flyover_appt_dismissed', 'flyover_next_offer',
                'flyover_reopen_block', 'flyover_boarding',
                'flyover_profile_draft', 'flyover_profile_saved', EDITING_KEY):
        st.session_state.pop(key, None)
    for key in list(st.session_state):
        if key.startswith('flyover_doc:'):
            del st.session_state[key]
    st.session_state['flyover_flash'] = 'Your new workflow is ready to explore.'
    st.rerun()


SAVE_FAILED = 'Could not update this step. Your progress has been kept. Try again.'


def _set_status(api_url: str, task_id: str, desired: str) -> None:
    """The shared status callback ("Mark as done" and the waiting button); it always targets
    `task_id`. Success and failure both leave the selected task and the page as they were.
    """
    data = st.session_state['flyover_data']
    task = next((item for item in data['workflow'] if item['id'] == task_id), None)
    if task is None or desired == task['status']:
        return
    try:
        result = client.change_status(api_url, data, task_id, desired)
    except (requests.RequestException, ValueError):
        st.session_state['flyover_status_error'] = SAVE_FAILED  # the old status stays shown
        return
    _record_update(task, result, api_url)


def _reopen(api_url: str, task_id: str) -> None:
    """Reopen task callback: undo a completion, unless a completed task still needs this one."""
    st.session_state.pop('flyover_reopen_block', None)
    data = st.session_state['flyover_data']
    task = next((item for item in data['workflow'] if item['id'] == task_id), None)
    if task is None:
        return
    try:
        result = client.reopen_task(api_url, data, task_id)
    except client.DependentCompleted as error:
        # Named and linked (in _status_feedback), so the student can reopen that one first.
        st.session_state['flyover_reopen_block'] = {
            'task_id': task_id, 'dependents': [item['id'] for item in error.dependents]}
        return
    except (requests.RequestException, ValueError):
        st.session_state['flyover_status_error'] = ('Could not reopen this step. Your progress '
                                                    'has been kept. Try again.')
        return
    _record_update(task, result, api_url)


def _note_waiting(result: dict) -> None:
    """Remember the day each step started waiting on an office ("Waiting since Dec 2").

    Call it before the new answer replaces st.session_state['flyover_data']. Only a change
    made in this session gets a date; a step that was already waiting shows no date.
    """
    since = st.session_state.setdefault(WAITING_KEY, {})
    before = {t['id']: t['status'] for t in st.session_state['flyover_data']['workflow']}
    for item in result['workflow']:
        if item['status'] != 'In Progress':
            since.pop(item['id'], None)
        elif before.get(item['id']) != 'In Progress':
            since[item['id']] = result['as_of']


def _record_update(task: dict, result: dict, api_url: str | None = None) -> dict:
    """The one success path for every status control: keep the API's answer, then celebrate.

    Every status control and "Mark this step completed" land here, so they give the same
    feedback. Confetti only for a new move to Completed, as the API returned it, never for the
    click alone. The flags are consumed once by _status_feedback, and reduce motion keeps the
    message. The selected task never changes here: the next suggested task is only offered.
    """
    _note_waiting(result)
    st.session_state['flyover_data'] = result
    st.session_state.pop('flyover_status_error', None)
    returned = next((item for item in result['workflow'] if item['id'] == task['id']), task)
    if returned['status'] == 'Completed' and task['status'] != 'Completed':
        st.session_state['flyover_celebrate'] = True
        upcoming = active_task(result['workflow'])
        # The boarding board is driven by this confirmed completion, never by the current
        # step merely changing (picking a task by hand is not finishing one). None = last task.
        st.session_state['flyover_boarding'] = {
            'done': task['title'], 'next': upcoming['title'] if upcoming else None,
            'next_id': upcoming['id'] if upcoming else None}
        if upcoming:
            st.session_state['flyover_next_offer'] = upcoming['id']
        st.session_state['flyover_flash'] = (
            f"{task['title']} completed. Next: {upcoming['title']}" if upcoming
            else 'All steps completed. Your route is assembled!')
        if api_url and not _cancel_task_reminders(api_url, task['id']):
            st.session_state['flyover_flash'] += (
                ' A reminder for this step could not be cancelled and may still arrive.')
    elif task['status'] == 'Completed' and returned['status'] != 'Completed':
        st.session_state['flyover_flash'] = (f"{task['title']} reopened. "
                                             f"Status: {returned['status']}.")
    else:
        st.session_state['flyover_flash'] = f"Status saved: {returned['status']}."
    return returned


def _status_control(data: dict, task: dict, api_url: str, widget: str, *,
                    resolve: bool = False, checklist_link: bool = False,
                    trailing=None) -> None:
    """The status buttons every surface uses (the open stop and the Checklist tab), in one
    row, each surface with its own widget keys. The status itself is shown as a label beside
    the title (_state_chip), not here; `trailing` adds the surface's own buttons at the end.

    To do / Waiting on office: "Mark as done" and "Waiting on office" (or "Waiting · Undo").
    Locked: which step comes first (and the blocker action when resolve=True).
    Done: Undo, which reopens the step.
    """
    status = task['status']
    with st.container(key=widget + '_row', horizontal=True, vertical_alignment='center'):
        if status in ('Ready', 'In Progress'):
            st.button('Mark as done', key=widget + ':done', type='primary',
                      icon=':material/check:', on_click=_set_status,
                      args=(api_url, task['id'], 'Completed'),
                      help='Completion is self-reported; prerequisites are enforced by the API.')
            waiting = status == 'In Progress'
            st.button('Waiting · Undo' if waiting else 'Waiting on office', key=widget + ':wait',
                      icon=':material/undo:' if waiting else ':material/hourglass_top:',
                      on_click=_set_status,
                      args=(api_url, task['id'], 'Ready' if waiting else 'In Progress'),
                      help=('Moves this step back to To do.' if waiting else
                            'Press this after you contact the office and are waiting for a reply.'))
        elif status == 'Blocked':
            by_id = {item['id']: item for item in data['workflow']}
            needs = [by_id[key]['title'] for key in task.get('prerequisites') or []
                     if key in by_id and by_id[key]['status'] != 'Completed']
            st.caption('Do “' + '”, “'.join(needs) + '” first.' if needs
                       else 'Something has to happen first. The checklist says what.')
            if checklist_link:
                st.button('Open checklist', key=widget + ':open', type='tertiary',
                          icon=':material/checklist:', on_click=go, args=('checklist', task['id']))
        else:
            st.button('Undo', key=widget + ':reopen', icon=':material/undo:',
                      on_click=_reopen, args=(api_url, task['id']),
                      help='Moves this step back out of your completed list.')
        if trailing:
            trailing()
    if resolve and status == 'Blocked':
        _resolve_section(task, api_url, where=':' + widget)


def _status_feedback(data: dict, boarding: dict | None) -> None:
    """What the last save did: confetti and board once, then the message and any choices.

    Drawn where the student is looking: under the map on Workflow and readiness, at the top
    of other pages. A toast repeats the message for a control further down the page.
    """
    by_id = {task['id']: task for task in data['workflow']}
    if st.session_state.pop('flyover_celebrate', False):
        _confetti()
    if boarding:
        st.html(_boarding_board(boarding))
    if error := st.session_state.pop('flyover_status_error', None):
        st.error(error)
        st.toast(error, icon=':material/error:')
    if flash := st.session_state.pop('flyover_flash', None):
        st.success(flash)
        st.toast(flash, icon=':material/check_circle:')
    if block := st.session_state.pop('flyover_reopen_block', None):
        task = by_id.get(block['task_id'])
        needing = [by_id[key] for key in block['dependents'] if key in by_id]
        if task and needing:
            names = ', '.join(item['title'] for item in needing)
            st.warning(f'{task["title"]} can’t be reopened yet: {names} depends on it and is '
                       f'completed. Reopen {names} first.')
            for item in needing:
                st.button(f'Go to {item["title"]}', key='flyover_reopen_dep:' + item['id'],
                          on_click=_select_task, args=(item['id'],), icon=':material/east:')
    offer = st.session_state.get('flyover_next_offer')
    if offer in by_id and offer != st.session_state.get(TASK_KEY) \
            and by_id[offer]['status'] != 'Completed':
        st.button(f'Next suggested: {by_id[offer]["title"]}', key='flyover_take_next',
                  on_click=_select_task, args=(offer,), icon=':material/arrow_forward:')


def _confetti() -> None:
    if st.session_state.get('flyover_reduce_motion'):
        return
    colors = ['#629677', '#777DA7', '#E6CCBE', '#E6B951', '#FFFFFF']
    particles = ''.join(
        f'<i style="--x:{(i * 37) % 100}%;--delay:{(i % 7) * .06}s;'
        f'--drift:{(i % 9 - 4) * 24}px;--color:{colors[i % len(colors)]};'
        f'--spin:{180 + i * 29}deg"></i>' for i in range(48))
    st.html(f'<div class="flyover-confetti" aria-hidden="true">{particles}</div>')


def _flaps(text: str) -> str:
    """Each letter in its own span, numbered for the left-to-right flip delay (--i)."""
    index = 0
    words = []
    for word in text.split(' '):
        letters = []
        for char in word:
            letters.append(f'<span class="flap" style="--i:{index}">{esc(char)}</span>')
            index += 1
        words.append('<span class="word">' + ''.join(letters) + '</span>')
        index += 1
    return ' '.join(words)


def _boarding_board(event: dict) -> str:
    """The departures board shown once, right after the API confirms a task is Completed.

    Screen readers hear one sentence (role=status); the flipping letters are hidden from them.
    With reduce motion the letters simply appear (style.css and reduce-motion.css).
    """
    done, upcoming = event['done'], event['next']
    rows = [('Departed', '✓ ' + done),
            ('Now boarding', upcoming) if upcoming else ('Arrived', 'All steps completed')]
    spoken = f'{done} completed. ' + (f'Now boarding: {upcoming}.' if upcoming
                                      else 'All steps completed.')
    body = ''.join(f'<div class="fly-board-row"><span class="fly-board-label">{esc(label)}</span>'
                   f'<span class="fly-board-value">{_flaps(value)}</span></div>'
                   for label, value in rows)
    return (f'<div class="fly-board" role="status" aria-label="{esc(spoken)}">'
            f'<div aria-hidden="true">{body}</div></div>')


def _board(title: str, changing: bool) -> str:
    """Departure-board title: every letter flips in, left to right, after a completion.

    While the boarding board is announcing the change, the title stays quiet for screen
    readers (aria-live off), so the new step is announced once, not twice.
    """
    state = ' is-changing' if changing else ''
    live = 'off' if changing else 'polite'
    words = _flaps(title)
    return (f'<div class="gate-title{state}" role="text" aria-live="{live}" aria-label="{esc(title)}">'
            + words + '</div>')


def _windows() -> list[dict]:
    """The student's weekly free times: this browser session only, never sent anywhere."""
    return st.session_state.setdefault('flyover_preferences', {}).setdefault('availability', [])


def _add_window() -> None:
    """Form callback: validate and merge the new free time, or say what is wrong."""
    st.session_state.pop('flyover_avail_error', None)
    new = {'day': st.session_state['fly_avail_day'], 'start': st.session_state['fly_avail_start'],
           'end': st.session_state['fly_avail_end']}
    try:
        merged = normalize_windows([*_windows(), new])
    except ValueError as error:
        st.session_state['flyover_avail_error'] = str(error).capitalize() + '.'
        return
    st.session_state['flyover_preferences']['availability'] = merged


def _remove_window(index: int) -> None:
    windows = _windows()
    if 0 <= index < len(windows):
        del windows[index]


def _dismiss_notice(key: str) -> None:
    st.session_state.setdefault('flyover_appt_dismissed', []).append(key)


def _availability_editor() -> None:
    st.caption(f'{TIMEZONE_LABEL}. Kept in this browser session only and never sent anywhere. '
               'This plans your visit; it does not book an appointment.')
    with st.form('fly_avail_form', border=False):
        day, start, end = st.columns([1.4, 1, 1])
        with day:
            st.selectbox('Day', DAYS, key='fly_avail_day')
        with start:
            st.time_input('From', value=time(9, 0), step=900, key='fly_avail_start')
        with end:
            st.time_input('To', value=time(12, 0), step=900, key='fly_avail_end')
        st.form_submit_button('Add free time', on_click=_add_window)
    if error := st.session_state.pop('flyover_avail_error', None):
        st.error(error)
    for index, window in enumerate(_windows()):
        label, remove = st.columns([4, 1], vertical_alignment='center')
        with label:
            st.write(describe_windows([window]))
        with remove:
            st.button('Remove', key=f'fly_avail_rm:{index}', on_click=_remove_window,
                      args=(index,), type='tertiary')


def _office_link(office: dict) -> str:
    """'View <office> hours source': the office's own page from the rules file, underlined.

    A missing or unsafe URL gives plain text, so a bad link never becomes clickable.
    """
    label = esc(f'View {office["name"]} hours source')
    if link := safe_url(office.get('source_url')):
        return (f'<a class="fly-office-src" href="{esc(link)}" target="_blank" '
                f'rel="noopener noreferrer">{label}</a>')
    return f'<span class="fly-office-src">{label}</span>'


def _appointment_notice(tasks: list[dict], as_of: str) -> None:
    """In-app notice when the current or next step has sourced appointment guidance."""
    guidance = first_with_guidance(task_queue(tasks))
    if guidance is None:
        return
    windows = _windows()
    key = notice_key(guidance, windows)
    if key in st.session_state.get('flyover_appt_dismissed', []):
        return  # dismissed; the same text stays in the task's checklist under Visit details
    task = next((t for t in tasks if t['id'] == guidance['task_id']), {})
    with st.container(key='fly_appt_notice'):
        st.markdown(f'**Appointment information for your next step:** {guidance["title"]}')
        _visit_fact(task, 'Appointments', 'appointment_rules', guidance['text'])
        # The same action links as the checklist, named for where they go.
        _task_action_links(task)
        if windows:
            st.caption(f'Your free times: {describe_windows(windows)}.')
            # One line per office on file (rules.json offices), else the honest no-hours note.
            # A time is only suggested from hours confirmed for the workflow's date; otherwise
            # the line says so and the office's own page follows it.
            for office in task.get('offices') or []:
                st.caption(match_line(office, windows, as_of))
                if not visit_hours(office, as_of)['confirmed']:
                    st.html(f'<div class="fly-sheet">{_office_link(office)}</div>')
            if not task.get('offices'):
                st.caption(NO_HOURS_NOTE)
        with st.expander('Your free times (optional)'):
            _availability_editor()
        st.button('Dismiss', key='fly_appt_dismiss', on_click=_dismiss_notice, args=(key,),
                  type='tertiary')


def _step_label(task: dict, tasks: list[dict]) -> str:
    """'Step 03 of 08 · Now boarding': numbered by progress (completed, then the queue)."""
    if task['status'] == 'Completed':
        return 'Completed · Reopen it from the status control'
    queue, counted = task_queue(tasks), _counted(tasks)
    done = sum(item['status'] == 'Completed' for item in counted)
    position = next((i for i, item in enumerate(queue) if item['id'] == task['id']), 0)
    where = 'Now boarding' if position == 0 else 'Later in your route'
    return f'Step {done + position + 1:02d} of {len(counted):02d} · {where}'


# The route's groups, by whether a step can be done now. (key, heading, note under it)
ROUTE_GROUPS = [
    ('Ready', 'Ready to start', ''),
    ('In Progress', 'Waiting on an office',
     'You contacted the office; mark the step done once it is sorted.'),
    ('Blocked', 'Not yet', 'These open after another step is done or on a later date.'),
]


def _route_groups(tasks: list[dict]) -> list[tuple[str, str, list[dict]]]:
    """(heading, note, tasks) for each group that has steps: Ready to start, Waiting on an
    office, Not yet (each in task_queue order), then Done and Skipped."""
    queue = task_queue(tasks)
    groups = [(heading, note, [t for t in queue if t['status'] == status])
              for status, heading, note in ROUTE_GROUPS]
    groups.append(('Done', '', [t for t in tasks if t['status'] == 'Completed']))
    groups.append(('Skipped', 'Not counted in your progress. Add a step back any time.',
                   [t for t in tasks if t.get('skipped') and t['status'] != 'Completed']))
    return [group for group in groups if group[2]]


def _counted(tasks: list[dict]) -> list[dict]:
    """The steps progress counts: every one the student has not skipped."""
    return [t for t in tasks if not t.get('skipped')]


def _skip(api_url: str, task_id: str, skipped: bool) -> None:
    """Skip (or add back) callback. The API's answer replaces the workflow."""
    data = st.session_state['flyover_data']
    task = next((item for item in data['workflow'] if item['id'] == task_id), None)
    if task is None:
        return
    try:
        result = client.set_skipped(api_url, data, task_id, skipped)
    except (requests.RequestException, ValueError):
        st.session_state['flyover_status_error'] = ('Could not update this step. Your progress '
                                                    'has been kept. Try again.')
        return
    st.session_state['flyover_data'] = result
    st.session_state.pop('flyover_status_error', None)
    if skipped:
        # Open the next step to do; the skipped one waits at the bottom of the route.
        upcoming = active_task(result['workflow'])
        st.session_state[TASK_KEY] = upcoming['id'] if upcoming else None
        st.session_state['flyover_flash'] = (f"Skipped: {task['title']}. Add it back any time "
                                             'from the bottom of your route.')
    else:
        st.session_state[TASK_KEY] = task_id
        st.session_state['flyover_flash'] = f"Added back: {task['title']}."



STOP_STYLE = {'Completed': 'done', 'Blocked': 'blocked', 'In Progress': 'waiting', 'Ready': 'ready'}
SKIP_HELP = ('Leave this step out of your route and progress. Only Recommended and Optional '
             'steps can be skipped. You can add it back from the bottom of your route.')


def _stop_extras(task: dict) -> str:
    """Small-step progress and the student's appointment, as chips beside a stop."""
    chips = ''
    ticked, total = step_progress(task)
    if total and task['status'] != 'Completed':
        chips += f'<span class="fly-soft">{ticked}/{total} steps</span>'
    if (appt := _appointment_text(task['id'])) and task['status'] != 'Completed':
        chips += f'<span class="fly-appt">📅 {esc(appt)}</span>'
    return chips


def _stop_hint(task: dict, by_id: dict, badge: str) -> str:
    """The one line of status under a collapsed stop, in the student's words."""
    if task['status'] == 'Completed':
        return ''  # the ✓ Done label says it
    missing = [by_id[key]['title'] for key in task.get('missing_prerequisites') or []
               if key in by_id]
    if missing:
        return '🔒 Do “' + '”, “'.join(missing) + '” first'
    unlocks = [b['unlocks_on'] for b in task.get('blockers') or [] if b.get('unlocks_on')]
    if unlocks:
        return '🔒 Opens ' + long_date(max(unlocks))
    return ''  # To do needs no words; Waiting on office has its own label


def _route_stop(data: dict, task: dict, api_url: str, boarding: dict | None) -> None:
    """A collapsed stop on the route, or the open one with everything needed to act on it."""
    tasks, by_id = data['workflow'], {t['id']: t for t in data['workflow']}
    skipped = bool(task.get('skipped')) and task['status'] != 'Completed'
    style = 'skipped' if skipped else STOP_STYLE.get(task['status'], 'ready')
    group = 'done' if task['status'] == 'Completed' else 'skipped' if skipped else 'ahead'
    marker = f'data-task="{esc(task["id"])}" data-group="{group}"'
    with st.container(key=f'fly_stop_{style}_{task["id"]}'):
        if skipped:
            text, action = st.columns([5, 1], vertical_alignment='center')
            with text:
                st.html(f'<div class="fly-stop" {marker}>'
                        f'<div><b>{esc(task["title"])}</b><div class="meta">'
                        f'{_category_chip(task)}{_priority_chip(task)}'
                        '<span class="hint">Skipped · not counted in your progress</span>'
                        '</div></div></div>')
            with action:
                st.button('Add back', key=f'fly_unskip:{task["id"]}', type='tertiary',
                          icon=':material/undo:', on_click=_skip,
                          args=(api_url, task['id'], False))
            return
        if task['id'] != selected_task_id(tasks):
            text, action = st.columns([5, 1], vertical_alignment='center')
            with text:
                badge = _due_badge(task, data['as_of'])
                hint = _stop_hint(task, by_id, badge)
                st.html(f'<div class="fly-stop" {marker}>'
                        f'<div><b>{esc(task["title"])}</b><div class="meta">'
                        f'{_category_chip(task)}{_priority_chip(task)}{_state_chip(task)}'
                        f'{badge}{_stop_extras(task)}'
                        + (f'<span class="hint">{esc(hint)}</span>' if hint else '')
                        + '</div></div></div>')
            with action:
                st.button('Open', key=f'fly_open:{task["id"]}', type='tertiary',
                          icon=':material/expand_more:', on_click=_select_task, args=(task['id'],))
            return
        # The open stop. Flip its title only when a completion just moved us here, never when
        # the student merely opened another stop.
        changing = bool(boarding) and boarding.get('next_id') == task['id']
        with st.container(key='flyover_gate'):
            st.html(f'<div class="gate-step" {marker}>{esc(_step_label(task, tasks))}</div>'
                    + _board(task['title'], changing)
                    + f'<div class="fly-gate-meta">{_category_chip(task)}{_priority_chip(task)}'
                    + f'{_state_chip(task)}{_due_badge(task, data["as_of"])}'
                    + f'{_stop_extras(task)}{_status_mark(task, "flyover_status")}</div>')
            with st.container(key='fly_gate_notes'):
                if note := due_note(task, data['as_of']):
                    getattr(st, note[0])(note[1] + _due_links(task))
                if task.get('next_action'):
                    st.info(task['next_action']['text'])
                for blocker in task.get('blockers') or []:
                    st.warning(blocker['explanation'])
                _registration_info(task)
                if task.get('prerequisites'):
                    st.button('What the steps before this one need', key=f'fly_pre:{task["id"]}',
                              type='tertiary', icon=':material/description:',
                              help='Documents to bring and our sources', on_click=_open_prereqs,
                              args=(task['id'],))
                if task['status'] == 'Blocked':
                    _resolve_section(task, api_url)

            def gate_trailing() -> None:
                if task['priority'] != 'Required' and task['status'] != 'Completed':
                    reason = client.skip_blocker(data, task['id'])
                    st.button('Skip this step', key='flyover_skip', type='tertiary',
                              icon=':material/do_not_disturb_on:', disabled=bool(reason),
                              help=reason or SKIP_HELP, on_click=_skip,
                              args=(api_url, task['id'], True))
                st.space('stretch')
                st.button('View checklist', key='flyover_checklist', on_click=go, type='tertiary',
                          args=('checklist', task['id']), icon=':material/checklist:')

            _status_control(data, task, api_url, 'flyover_status', trailing=gate_trailing)


def _workflow(data: dict, api_url: str, boarding: dict | None = None) -> None:
    """Your route: every step once, in order. The open stop has its status and details."""
    tasks = data['workflow']
    counted = _counted(tasks)
    done = sum(task['status'] == 'Completed' for task in counted)
    pieces = map_piece_count(done, len(counted))
    progress = map_progress(done, len(counted))
    previous_done = st.session_state.get('flyover_map_done', done)
    st.session_state['flyover_map_done'] = done
    with st.container(key='flyover_workflow'):
        st.html(flight_map(progress, animate=done > previous_done and not st.session_state.get('flyover_reduce_motion'),
                           previous=map_progress(previous_done, len(counted))))
        # The API's answer is already in `data`; the feedback below only describes it.
        _status_feedback(data, boarding)
        head, meter = st.columns([2, 1], vertical_alignment='bottom')
        with head:
            st.subheader('Your route')
            st.caption(f'{pieces} of 3 route pieces assembled · Open any stop to see what it '
                       'needs. A step that another one needs always comes before it.')
        with meter:
            width = 100 * done / len(counted) if counted else 0
            skipped = len(tasks) - len(counted)
            st.html(f'<div class="fly-meter" role="status"><b>{done} of {len(counted)} steps '
                    f'complete · {len(counted) - done} still ahead</b>'
                    + (f'<small>{skipped} skipped</small>' if skipped else '')
                    + f'<div class="bar"><span style="width:{width:.0f}%"></span></div></div>')
        if not tasks:
            st.info('No workflow steps are available. Generate a profile or try again.')
            return
        if active_task(tasks) is None:
            st.success('Your checklist is complete. Confirm requirements with the relevant offices before your visit.')
        days = [d for t in counted if (d := _days_left(t, data['as_of'])) is not None]
        overdue, soon = sum(d < 0 for d in days), sum(0 <= d <= 7 for d in days)
        if overdue or soon:
            parts = ([f'<span class="fly-due over">{overdue} overdue</span>'] if overdue else []) + (
                [f'<span class="fly-due soon">{soon} due in the next 7 days</span>'] if soon else [])
            st.html(f'<div class="fly-due-summary">{"".join(parts)}</div>')
        selected = selected_task_id(tasks)
        with st.container(key='fly_route'):
            for heading, note, items in _route_groups(tasks):
                if heading == 'Done':
                    # History stays folded away, unless the open step is one of them.
                    with st.expander(f'Done · {len(items)}', icon=':material/check_circle:',
                                     expanded=selected in {t['id'] for t in items}):
                        for task in items:
                            _route_stop(data, task, api_url, boarding)
                    continue
                st.html(f'<div class="fly-route-label">{esc(heading)} '
                        f'<span class="count">{len(items)}</span></div>'
                        + (f'<p class="fly-route-note">{esc(note)}</p>' if note else ''))
                for task in items:
                    _route_stop(data, task, api_url, boarding)
        _appointment_notice(tasks, data['as_of'])
    by_id = {task['id']: task for task in tasks}
    if (opened := st.session_state.pop('flyover_prereq_open', None)) in by_id:
        _prereq_dialog(by_id[opened], by_id)


def _office_hours(task: dict, as_of: str) -> None:
    """Compact office rows, shared by the "Before you go" preview and the Checklist tab.

    Hours only when confirmed for the workflow's date; otherwise show a dated reference.
    Each office name links directly to its source page.
    """
    offices = task.get('offices') or []
    if not offices:
        return
    windows = _windows()
    st.markdown('#### Office hours')
    for office in offices:
        with st.container():  # unkeyed: the preview and checklist may show the same task
            st.markdown(f'**{office["name"]}**' + _source_tags([office.get('source_url')]),
                        unsafe_allow_html=True)
            if office.get('address'):
                st.caption(office['address'])
            check = visit_hours(office, as_of)
            if check['confirmed']:
                st.write(hours_summary(office) + ' (Pacific time)')
                st.caption(office['period_note'])
                for closure in upcoming_closures(office, as_of):
                    st.caption('Listed closure · ' + closure)
                if windows:
                    st.caption(match_line(office, windows, as_of))
            elif check['reason'] == 'no_hours':
                st.markdown('**No hours published**')
                st.caption(check['detail'] + ' Check the official office page before visiting.')
            else:
                st.markdown(f'**{HOURS_NOT_CONFIRMED}** ({long_date(as_of)}).')
                st.caption(check['detail'] + ' Check the official office page before visiting.')
                # Kept as dated reference only: the source's own period words, its retrieval
                # date and verification state. No free-time match is worked out from these.
                with st.expander('Reference only: the hours this office published'):
                    st.caption(f'{office["period_note"]} Retrieved '
                               f'{long_date(office["retrieved_on"])}.')
                    st.write(hours_summary(office) + ' (Pacific time)')
                    for closure in office.get('closures') or []:
                        st.caption(f'Listed closure · {long_date(closure["date"])}: '
                                   f'{closure["note"]}')



def _task_action_links(task: dict) -> None:
    """Links to where the student acts, each labelled by its real destination."""
    for action in task_actions(task, source_label):
        st.link_button(action['label'], action['url'], type='primary', width='stretch')
        if action['note']:
            st.caption(action['note'])


def _visit_fact(task: dict, label: str, field: str, value: str, shown: str | None = None) -> None:
    """A visit fact as sourced, with its evidence one click away (never a repeated badge).
    `shown` is how to display it (a phone number as a call link); sources match `value`."""
    st.markdown(f'**{label}:** {shown or value}' + _fact_tags(task, field, value),
                unsafe_allow_html=True)


def _registration_info(task: dict) -> None:
    window = task.get('registration_window')
    if not window:
        return
    term = ENROLLMENT_TERMS[window['term']]
    if window.get('needs') == 'published_period':
        text = f'{term} priority-group dates are not available in this guide yet.'
    elif window.get('needs') == 'enrollment_priority':
        text = f'Choose your enrollment priority in Profile setup to see your {term} registration information.'
    else:
        start = date.fromisoformat(window['starts_on']).strftime('%b %d, %Y')
        end = window.get('ends_on')
        dates = (start + ' to ' + date.fromisoformat(end).strftime('%b %d, %Y')
                 if end and end != window['starts_on'] else start)
        label = ENROLLMENT_PRIORITIES[window['priority']]
        text = f'{label} · {term} registration ' + ('begins ' if end is None else 'period: ') + dates + '.'
    st.info(text + ' Check your exact appointment date and time in '
            '[eServices](https://ps.losrios.edu/). Enter the date you actually register '
            'separately to calculate your payment deadline.')
    if url := safe_url(window.get('source_url')):
        label = ('Los Rios Fall 2026 priority dates · archived May 17, 2026'
                 if 'web.archive.org' in url else 'Official CRC priority registration dates')
        st.caption(f'[{label}]({url})')


# The months each semester covers on the office calendar, and its name.
SEMESTERS = {'fall_2026': ('Fall 2026', [(2026, month) for month in range(8, 13)]),
             'spring_2027': ('Spring 2027', [(2027, month) for month in range(1, 6)])}
CAL_LEGEND = (('open', 'Open'), ('closed', 'Holiday or closed'), ('weekend', 'Weekend'),
              ('unknown', 'Not confirmed'))


def _semester(profile: dict, as_of: str) -> str:
    """The student's term from Profile setup; with none, the term the workflow's date is in."""
    term = profile.get('enrollment_term')
    if term in SEMESTERS:
        return term
    return 'spring_2027' if date.fromisoformat(as_of) >= date(2027, 1, 1) else 'fall_2026'


def _cal_pick(key: str, value) -> None:
    st.session_state[key] = value


def _office_calendar(task: dict, data: dict) -> None:
    """A month of one office's days for the student's semester: open, holiday, weekend or not
    confirmed, from the office's own sources. Pick a day to see its hours or the reason."""
    listed = task.get('offices') or []
    if not listed:
        return
    st.markdown('#### Office calendar')
    # An office that publishes no hours gets no calendar: it would only be guesses.
    offices = [office for office in listed if office.get('weekly_hours')]
    for office in listed:
        if not office.get('weekly_hours'):
            st.caption(f'{office["name"]} doesn’t publish its office hours, so there’s no '
                       'calendar for it. Call or email the office to book a time before you go.')
    if not offices:
        return
    by_id = {office['office_id']: office for office in offices}
    pick_key = f'fly_cal_office:{task["id"]}'
    if len(offices) > 1:
        office_id = st.segmented_control(
            'Office', list(by_id), format_func=lambda key: by_id[key]['name'], key=pick_key,
            default=offices[0]['office_id'], label_visibility='collapsed') or offices[0]['office_id']
    else:
        office_id = offices[0]['office_id']
    office = by_id[office_id]
    st.markdown(f'**{office["name"]}**' + _source_tags([office.get('source_url')]),
                unsafe_allow_html=True)
    if office.get('address'):
        st.caption(office['address'])

    as_of = date.fromisoformat(data['as_of'])
    label, months = SEMESTERS[_semester(data['student_profile'], data['as_of'])]
    month_key = f'fly_cal_month:{task["id"]}'
    if st.session_state.get(month_key) not in range(len(months)):
        here = (as_of.year, as_of.month)
        st.session_state[month_key] = months.index(here) if here in months else 0
    index = st.session_state[month_key]
    year, month = months[index]
    with st.container(key='fly_cal_nav'):
        back, title, ahead = st.columns([1, 4, 1], vertical_alignment='center')
        with back:
            st.button('Previous month', key='fly_cal_prev', icon=':material/chevron_left:',
                      type='tertiary', disabled=index == 0,
                      on_click=_cal_pick, args=(month_key, index - 1))
        with title:
            st.html(f'<div class="fly-cal-title">{calendar.month_name[month]} {year} · '
                    f'{esc(label)}</div>')
        with ahead:
            st.button('Next month', key='fly_cal_next', icon=':material/chevron_right:',
                      type='tertiary', disabled=index == len(months) - 1,
                      on_click=_cal_pick, args=(month_key, index + 1))

    day_key = f'fly_cal_day:{task["id"]}'
    appt = _appointment(task['id']) or {}
    chosen = st.session_state.get(day_key)
    if not chosen or date.fromisoformat(chosen).month != month:
        chosen = (as_of if (as_of.year, as_of.month) == (year, month)
                  else date(year, month, 1)).isoformat()
    with st.container(key='fly_cal_grid'):
        st.html('<div class="fly-cal-head">' + ''.join(
            f'<span>{name}</span>' for name in ('Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'))
            + '</div>')
        for week in calendar.Calendar(firstweekday=6).monthdatescalendar(year, month):
            for column, day in zip(st.columns(7, gap='xxsmall'), week, strict=True):
                if day.month != month:
                    continue
                status = day_status(office, day)
                flags = ('sel' if day.isoformat() == chosen else 'day') + (
                    'today' if day == as_of else '') + (
                    'appt' if day.isoformat() == appt.get('date') else '')
                with column, st.container(key=f'fly_cal_{status["kind"]}_{flags}_{day:%Y%m%d}'):
                    # The day's short text is emphasis, so a phone can hide it (style.css).
                    short = f'*{status["short"]}*' if status['short'] else ' '
                    st.button(f'{day.day}  \n{short}',
                              key=f'fly_cal_pick:{day.isoformat()}', width='stretch',
                              on_click=_cal_pick, args=(day_key, day.isoformat()))
    st.html('<div class="fly-cal-legend">' + ''.join(
        f'<span><i class="sw {kind}"></i>{text}</span>' for kind, text in CAL_LEGEND)
        + ('<span>📅 Your appointment</span>' if appt else '') + '</div>')

    picked = date.fromisoformat(chosen)
    status = day_status(office, picked)
    heading = f'{picked:%A}, {picked:%B} {picked.day}' + (' · today' if picked == as_of else '')
    with st.container(key='fly_cal_detail'):
        st.markdown(f'**{heading}**')
        if picked.isoformat() == appt.get('date'):
            st.markdown('📅 Your appointment: ' + _appointment_text(task['id']))
        st.markdown(esc(status['detail']) + _source_tags([status['source']]),
                    unsafe_allow_html=True)


STEP_GROUPS = (('prepare', 'Prepare', ':material/inventory_2:'),
               ('book', 'Book', ':material/event:'), ('do', 'Go and do it', ':material/check_circle:'))


def _fact_rule_ids(task: dict, field: str, text: str) -> list[str]:
    guide = task.get('before_you_go') or {}
    return [c['rule_id'] for c in guide.get('citations') or []
            if c.get('field') == field and c.get('text') == text]


def _step_links(task: dict, rule_id: str) -> str:
    return ''.join(f' [Source ↗]({url})' for source in task.get('sources') or []
                   if source.get('rule_id') == rule_id and (url := safe_url(source.get('url'))))


def _step_state(task_id: str) -> dict:
    """{step id: ticked?} for one task, kept for this session (like documents on hand)."""
    return st.session_state.setdefault('steps_done', {}).setdefault(task_id, {})


def _step_items(task: dict) -> list[tuple[str, str, str]]:
    """(key, kind, label) for every tickable item: the task's steps, and its documents as
    Prepare items, so "what to bring" lives in the same list."""
    guide = task.get('before_you_go') or {}
    # A document a step already covers (same source) is not listed twice.
    step_rules = {step['rule_id'] for step in task.get('steps') or []}
    items = [(f'flyover_doc:{task["id"]}:{doc}', 'prepare',
              (doc if doc.lower().startswith('bring') else 'Bring: ' + doc)
              + _fact_links(task, 'required_documents', doc))
             for doc in dict.fromkeys(guide.get('required_documents') or [])
             if not set(_fact_rule_ids(task, 'required_documents', doc)) <= step_rules]
    items += [(f'flyover_step:{task["id"]}:{step["id"]}', step['kind'],
               step['text'] + _step_links(task, step['rule_id']))
              for step in task.get('steps') or []]
    return items


def step_progress(task: dict) -> tuple[int, int]:
    """(ticked, total) small steps for a task in this session."""
    done = _step_state(task['id'])
    docs = st.session_state.get('documents_on_hand', {}).get(task['id'], {})
    items = _step_items(task)
    ticked = sum(bool(docs.get(key.split(':', 2)[2]) if key.startswith('flyover_doc:')
                      else done.get(key.rsplit(':', 1)[1])) for key, _, _ in items)
    return ticked, len(items)


def _appointment(task_id: str) -> dict | None:
    return st.session_state.get('appointments', {}).get(task_id)


def _appointment_text(task_id: str) -> str:
    """'Aug 20, 10:00 AM' for a recorded appointment; '' = none."""
    if not (appt := _appointment(task_id)):
        return ''
    day = date.fromisoformat(appt['date'])
    at = f', {clock(time.fromisoformat(appt["time"]))}' if appt.get('time') else ''
    return f'{day:%b} {day.day}{at}'


def _keep_appointment(task_id: str) -> None:
    day = st.session_state.get(f'fly_appt_day:{task_id}')
    at = st.session_state.get(f'fly_appt_time:{task_id}')
    appointments = st.session_state.setdefault('appointments', {})
    if day is None:
        appointments.pop(task_id, None)
    else:
        appointments[task_id] = {'date': day.isoformat(),
                                 'time': at.strftime('%H:%M') if at else None}


def _clear_appointment(task_id: str) -> None:
    st.session_state.setdefault('appointments', {}).pop(task_id, None)
    for key in (f'fly_appt_day:{task_id}', f'fly_appt_time:{task_id}'):
        st.session_state.pop(key, None)


def _appointment_section(data: dict, task: dict) -> None:
    """Where the student records the visit they booked; warns if an office is closed then."""
    task_id = task['id']
    appt = _appointment(task_id) or {}
    day_key, time_key = f'fly_appt_day:{task_id}', f'fly_appt_time:{task_id}'
    if day_key not in st.session_state:
        st.session_state[day_key] = date.fromisoformat(appt['date']) if appt.get('date') else None
    if time_key not in st.session_state:
        st.session_state[time_key] = time.fromisoformat(appt['time']) if appt.get('time') else None
    with st.container(key='fly_appt_box'):
        day_col, time_col = st.columns(2)
        with day_col:
            st.date_input('My appointment date', key=day_key, on_change=_keep_appointment,
                          args=(task_id,), help='Only for your own planning. Nothing is booked.')
        with time_col:
            st.time_input('Time (optional)', key=time_key, step=900, on_change=_keep_appointment,
                          args=(task_id,))
        if appt.get('date'):
            day = date.fromisoformat(appt['date'])
            at = time.fromisoformat(appt['time']) if appt.get('time') else None
            for office in task.get('offices') or []:
                if not office.get('weekly_hours'):
                    continue  # publishes no hours: nothing to check against
                if found := appointment_check(office, day, at):
                    getattr(st, found[0])(found[1])
            st.button('Clear appointment', key=f'fly_appt_clear:{task_id}', type='tertiary',
                      icon=':material/close:', on_click=_clear_appointment, args=(task_id,))


def _task_steps(data: dict, task: dict, api_url: str) -> None:
    """The task's small checklist: Prepare, Book (with the appointment date), Go and do it."""
    items = _step_items(task)
    if not items:
        st.caption('No step-by-step guidance on file yet. Check the official page below.')
        return
    done = _step_state(task['id'])
    docs = st.session_state.setdefault('documents_on_hand', {}).setdefault(task['id'], {})
    has_book = any(kind == 'book' for _, kind, _ in items)
    with st.container(key='fly_cl_steps'):
        for kind, heading, icon in STEP_GROUPS:
            group = [(key, label) for key, k, label in items if k == kind]
            if not group:
                continue
            st.markdown(f'{icon} **{heading}**')
            for key, label in group:
                is_doc = key.startswith('flyover_doc:')
                name = key.split(':', 2)[2] if is_doc else key.rsplit(':', 1)[1]
                store = docs if is_doc else done
                if key not in st.session_state:
                    st.session_state[key] = store.get(name, False)
                store[name] = st.checkbox(label, key=key)
            if kind == 'book' and has_book:
                _appointment_section(data, task)
        ticked, total = step_progress(task)
        st.caption(f'{ticked} of {total} steps ticked · your own list for this session, not an '
                   'eligibility decision.')
        if ticked == total and task['status'] in ('Ready', 'In Progress'):
            st.success('Everything here is ticked. Is this step done?')
            st.button('Mark as done', key='fly_steps_done', type='primary',
                      icon=':material/check:', on_click=_set_status,
                      args=(api_url, task['id'], 'Completed'))


def _checklist(data: dict, task: dict, api_url: str) -> None:
    """One task, in the order a student uses it: what to do, what to bring, how to contact
    and book. Every fact appears once, with its source beside it."""
    st.markdown('### ' + task['title'])
    st.html(f'<div class="fly-card-meta">{_category_chip(task)}{_priority_chip(task)}'
            f'{_state_chip(task)}{_due_badge(task, data["as_of"])}{_stop_extras(task)}'
            f'{_status_mark(task, "flyover_checklist_status")}</div>')
    # The shared status buttons (Mark as done, Waiting on office, Undo); the Checklist's keys.
    _status_control(data, task, api_url, 'flyover_checklist_status')
    guide = task.get('before_you_go') or {}

    with st.container(key='fly_cl_todo'):
        st.markdown('#### What to do')
        if note := due_note(task, data['as_of']):
            getattr(st, note[0])(note[1] + _due_links(task))
        for blocker in task.get('blockers') or []:
            st.warning(blocker['explanation'])
        _registration_info(task)
        _resolve_section(task, api_url)
        _task_steps(data, task, api_url)
        # Tips that aren't already a step (a step's own source needs no second line).
        step_rules = {step['rule_id'] for step in task.get('steps') or []}
        tips = [tip for tip in dict.fromkeys(guide.get('warnings') or [])
                if not set(_fact_rule_ids(task, 'warnings', tip)) <= step_rules]
        if tips:
            with st.expander(f'Good to know · {len(tips)}', icon=':material/lightbulb:'):
                st.markdown('\n'.join(f'- {tip}{_fact_links(task, "warnings", tip)}'
                                       for tip in tips))

    with st.container(key='fly_cl_contact'):
        st.markdown('#### Contact and book')
        missing = []
        for label, field in VISIT_FACTS:
            if not (value := guide.get(field)):
                missing.append(label)
                continue
            # A phone number is itself the call link, so it appears once, with its source.
            tel = phone_link(value) if field == 'phone' else None
            _visit_fact(task, label, field, value, f'[{value}]({tel})' if tel else None)
        # Web pages to act on; the phone number above is already a call link.
        for action in task_actions(task, source_label):
            if action['url'].startswith('tel:'):
                continue
            st.link_button(action['label'], action['url'], type='primary', width='stretch')
            if action['note']:
                st.caption(action['note'])
        st.button('Talk to the office (phone, visit or email)', key='fly_cl_handoff',
                  icon=':material/record_voice_over:', on_click=go, args=('handoff', task['id']),
                  help='Write your question in any language; get English to say or send.')
        _office_calendar(task, data)
        if missing:
            # One quiet line for everything not on file.
            st.caption(f'Not listed yet: {", ".join(missing)}. Ask the office.')

    _reminder_section(data, task, api_url)


PACIFIC = ZoneInfo('America/Los_Angeles')
TEST_SENDER_NOTE = ("While the team uses Resend's test sender, only the Resend account's own "
                    'email address can receive reminders.')
# What each email-service status means for the student, in plain words.
REMINDER_STATUS_TEXT = {
    'scheduled': ('info', 'Waiting to be sent at the time you picked.'),
    'queued': ('info', 'About to be sent.'),
    'sent': ('info', 'Sent. It should reach your inbox in a minute or two.'),
    'delivered': ('success', ("Delivered to your email provider. Can't see it? Check Spam and "
                             'Promotions.')),
    'opened': ('success', 'Delivered and opened.'),
    'clicked': ('success', 'Delivered and opened.'),
    'delivery_delayed': ('warning', ("Delayed: the email service is still trying (for up to "
                                    '14 hours).')),
    'canceled': ('info', 'Cancelled. It will not be sent.'),
    'bounced': ('error', 'Not delivered: your email provider rejected it. ' + TEST_SENDER_NOTE),
    'failed': ('error', 'Not delivered: the email service could not send it. ' + TEST_SENDER_NOTE),
    'suppressed': ('error', 'Not sent: this address is on the email service\'s blocked list.'),
    'complained': ('warning', 'Delivered, but marked as spam.'),
}


def _reminders() -> list[dict]:
    """Reminders scheduled in this session: Resend holds them, we keep their IDs to cancel."""
    return st.session_state.setdefault('flyover_reminders', [])


def _when(iso: str) -> str:
    return f'{datetime.fromisoformat(iso).astimezone(PACIFIC):%a %b %d, %I:%M %p} Pacific'


def _cancel_task_reminders(api_url: str, task_id: str) -> bool:
    """Cancel this task's pending reminders (on completion). False if any wasn't confirmed."""
    confirmed = True
    for reminder in [r for r in _reminders() if r['task_id'] == task_id]:
        try:
            client.cancel_reminder(api_url, reminder['reminder_id'])
        except client.ReminderError:
            confirmed = False  # kept in the list, so the student can try Cancel again
            continue
        _reminders().remove(reminder)
    return confirmed


def _cancel_one(api_url: str, reminder_id: str) -> None:
    """Cancel button callback."""
    reminder = next((r for r in _reminders() if r['reminder_id'] == reminder_id), None)
    if reminder is None:
        return
    try:
        client.cancel_reminder(api_url, reminder_id)
    except client.ReminderError as error:
        st.session_state['flyover_reminder_note'] = (reminder['task_id'], 'error', str(error))
        return
    _reminders().remove(reminder)
    st.session_state['flyover_reminder_note'] = (reminder['task_id'], 'info',
                                                 'Reminder cancelled.')


def _check_status(api_url: str, reminder_id: str) -> None:
    """Check status callback: ask the email service what happened to this reminder."""
    try:
        event = client.reminder_status(api_url, reminder_id)
    except client.ReminderError as error:
        result = ('error', str(error))
    else:
        result = REMINDER_STATUS_TEXT.get(event, ('info', 'Status unknown. Try again later.'))
    st.session_state.setdefault('flyover_reminder_status', {})[reminder_id] = result


def _reminder_section(data: dict, task: dict, api_url: str) -> None:
    """Email me a reminder: one scheduled email through the API (Resend), for this task."""
    email = (st.session_state.get('flyover_account') or {}).get('email')
    if task['status'] == 'Completed' or not email:
        return
    st.markdown('#### Email me a reminder')
    today = datetime.now(PACIFIC).date()
    with st.form(f'fly_reminder_form:{task["id"]}', border=False):
        day_col, time_col = st.columns(2)
        with day_col:
            day = st.date_input('Day', value=today + timedelta(days=1), min_value=today,
                                max_value=today + timedelta(days=30),
                                key=f'fly_rem_day:{task["id"]}')
        with time_col:
            at = st.time_input('Time (Pacific)', value=time(9, 0), step=900,
                               key=f'fly_rem_time:{task["id"]}')
        consent = st.checkbox(f'Email this reminder to {masked(email)}',
                              key=f'fly_rem_ok:{task["id"]}')
        submitted = st.form_submit_button('Schedule reminder')
    st.caption("A nudge to act on this step. It doesn't book anything, and the demo only emails "
               'addresses the team allowed. Reminders use today’s real date and time, not the '
               'demo’s date.')
    if submitted:
        if not consent:
            st.error('Tick the box to agree to the email first.')
        elif day is None or at is None:
            st.error('Choose a day and a time.')
        else:
            send_at = datetime.combine(day, at, tzinfo=PACIFIC)
            try:
                with st.spinner('Scheduling your reminder…'):
                    result = client.schedule_reminder(api_url, data, email, task['id'], send_at,
                                                      str(uuid.uuid4()))
            except client.ReminderError as error:
                st.error(str(error))
            else:
                _reminders().append({'reminder_id': result['reminder_id'], 'task_id': task['id'],
                                     'send_at': result['send_at']})
                st.success(f'Reminder set for {_when(result["send_at"])}. It will arrive even '
                           'if you close this page.')
    note = st.session_state.pop('flyover_reminder_note', None)
    if note and note[0] == task['id']:
        (st.error if note[1] == 'error' else st.info)(note[2])
    for reminder in [r for r in _reminders() if r['task_id'] == task['id']]:
        line, button = st.columns([4, 1], vertical_alignment='center')
        with line:
            st.write(f'Reminder: {_when(reminder["send_at"])}')
        with button:
            st.button('Cancel', key=f'fly_rem_cancel:{reminder["reminder_id"]}', type='tertiary',
                      on_click=_cancel_one, args=(api_url, reminder['reminder_id']))
        st.button('Check status', key=f'fly_rem_status:{reminder["reminder_id"]}',
                  type='tertiary', on_click=_check_status, args=(api_url, reminder['reminder_id']))
        if shown := st.session_state.get('flyover_reminder_status', {}).get(
                reminder['reminder_id']):
            kind, text = shown
            getattr(st, kind)(text)


def _resolve(api_url: str, task_id: str) -> None:
    """Button callback: ask the API to resolve the blocker, then show only what it returns."""
    st.session_state.pop('flyover_resolve_error', None)
    try:
        result, draft = client.resolve_blocker(api_url, st.session_state['flyover_data'], task_id)
    except (requests.RequestException, ValueError):
        # Nothing changed on screen; the API's own reason text stays out of the page.
        st.session_state['flyover_resolve_error'] = task_id
        return
    _note_waiting(result)
    st.session_state['flyover_data'] = result
    # None = the API had no draft for this blocker; the step still moved to "waiting on an office".
    st.session_state['flyover_email'] = {'task_id': task_id, 'draft': draft}


def _resolve_section(task: dict, api_url: str, where: str = '') -> None:
    """For a blocked task: the "Resolve blocker" button and, once used, the API's email draft.

    `where` keeps the button's key unique when a row's Edit status shows it on the same page.
    """
    if task['status'] == 'Blocked' and task.get('next_action'):
        st.button('Resolve blocker', key='flyover_resolve:' + task['id'] + where, on_click=_resolve,
                  args=(api_url, task['id']), icon=':material/mail:',
                  help='Marks the missing step as waiting on an office and drafts an email to send.')
    if st.session_state.get('flyover_resolve_error') == task['id']:
        st.error('Could not resolve this blocker. Your progress has been kept. Try again.')
    email = st.session_state.get('flyover_email') or {}
    if email.get('task_id') != task['id']:
        return
    if draft := email.get('draft'):
        st.warning('Draft email. Fill in the placeholders, review it, and send it '
                   'yourself. Nothing has been sent.')
        st.code(f'Subject: {draft["subject"]}\n\n{draft["body"]}', language=None, wrap_lines=True)
    else:
        st.info('The missing step is now waiting on an office. No email draft is available.')


def _pill(status: str) -> str:
    css, symbol = PILLS.get(status, ('neutral', '?'))
    label = STATUS_LABELS.get(status, status or 'Unknown')
    return f'<span class="fly-pill {css}">{symbol} {esc(label)}</span>'


def _priority_chip(task: dict) -> str:
    """Only Required steps stand out ("Must do"); the others are a quiet word."""
    if task.get('priority') == 'Required':
        return '<span class="gate-priority must">Must do</span>'
    return f'<span class="fly-soft">{esc(task.get("priority") or "")}</span>'


def _category_chip(task: dict) -> str:
    """🏫 School, 🛂 Immigration, 🚗 DMV, 🏦 Bank or 💼 SSN & work; '' = no category."""
    category = task.get('category') or ''
    if category not in CATEGORIES:
        return ''
    icon, label = CATEGORIES[category]
    return f'<span class="fly-cat {category}">{icon} {esc(label)}</span>'


def _state_chip(task: dict) -> str:
    """A label only when the status says something: waiting on an office, or done."""
    if task['status'] == 'Completed':
        return '<span class="fly-state done">✓ Done</span>'
    if task['status'] != 'In Progress' or task.get('skipped'):
        return ''
    since = (st.session_state.get(WAITING_KEY) or {}).get(task['id'])
    if since:
        day = date.fromisoformat(since)
        return f'<span class="fly-state waiting">⏳ Waiting since {day:%b} {day.day}</span>'
    return '<span class="fly-state waiting">⏳ Waiting on office</span>'


def _status_mark(task: dict, widget: str) -> str:
    """The status in words for screen readers (the labels and buttons show it to everyone)."""
    status = task['status']
    return (f'<span class="fly-sr" data-widget="{esc(widget)}" data-status="{esc(status)}">'
            f'Status: {esc(STATUS_LABELS.get(status, status))}</span>')


def _days_left(task: dict, as_of: str) -> int | None:
    """Days from the workflow's date to the task's due date; None = no date or nothing due."""
    due = task.get('due') or {}
    if not due.get('due_on') or task['status'] == 'Completed' or task.get('skipped'):
        return None
    return (date.fromisoformat(due['due_on']) - date.fromisoformat(as_of)).days


def _due_badge(task: dict, as_of: str) -> str:
    """'Overdue', 'Due today', 'Due in 3 days' or 'Due Sep 4' beside a step; '' = no date."""
    days = _days_left(task, as_of)
    if days is None:
        return ''
    due_on = date.fromisoformat(task['due']['due_on'])
    if days < 0:
        return f'<span class="fly-due over">Overdue · was due {due_on:%b} {due_on.day}</span>'
    text = ('Due today' if days == 0 else 'Due tomorrow' if days == 1
            else f'Due in {days} days' if days <= 7 else f'Due {due_on:%b} {due_on.day}')
    return f'<span class="fly-due {"soon" if days <= 7 else "later"}">{text}</span>'


def _open_prereqs(task_id: str) -> None:
    st.session_state['flyover_prereq_open'] = task_id
    st.session_state['flyover_quote'] = st.session_state.get('flyover_quote', -1) + 1


SITE_NAMES = {
    'crc.losrios.edu': 'Cosumnes River College', 'losrios.edu': 'Los Rios Colleges',
    'dmv.ca.gov': 'California DMV', 'ssa.gov': 'Social Security', 'i94.cbp.dhs.gov': 'U.S. CBP (I-94)',
    'cbp.gov': 'U.S. Customs and Border Protection', 'fmjfee.com': 'SEVIS I-901 fee site',
    'studyinthestates.dhs.gov': 'Study in the States (DHS)', 'ice.gov': 'U.S. ICE',
}


ACRONYMS = {'real id': 'REAL ID', 'id': 'ID', 'ssn': 'SSN', 'sevis': 'SEVIS', 'dmv': 'DMV',
            'crc': 'CRC', 'i94': 'I-94', 'i 94': 'I-94', 'f 1': 'F-1'}


def source_label(url: str | None) -> str:
    """'Cosumnes River College · International students office', instead of a rule ID."""
    if not (link := safe_url(url)):
        return 'Official source'
    host = urlsplit(link).hostname.removeprefix('www.')
    site = SITE_NAMES.get(host) or next(
        (name for domain, name in SITE_NAMES.items() if host.endswith('.' + domain)), host)
    page = [part for part in urlsplit(link).path.split('/') if part]
    words = page[-1].replace('-', ' ').replace('_', ' ').strip() if page else ''
    words = re.sub(r'(\s+[a-z]{2,5}\s?\d+)+$', '', words)  # drop form codes like "ffdl 8"
    # Keep the acronyms students know in capitals ("REAL ID", "SSN"), not "real id".
    words = re.sub(r'\b(real id|id|ssn|sevis|dmv|crc|i94|i 94|f 1)\b',
                   lambda m: ACRONYMS[m.group(1)], words)
    return f'{site} · {words[:1].upper()}{words[1:]}' if words else site


def _source_tags(urls: list[str | None]) -> str:
    """Compact source links; never emit an unsafe or duplicate URL."""
    links = dict.fromkeys(link for url in urls if (link := safe_url(url)))
    return ''.join(
        f' <a class="fly-source-tag" href="{esc(url)}" target="_blank" '
        f'rel="noopener noreferrer" title="{esc(source_label(url))}" '
        f'aria-label="Source: {esc(source_label(url))}">Source ↗</a>' for url in links)


def _fact_urls(task: dict, field: str, text: str) -> list[str]:
    """Match this exact fact's rule IDs to the task's source URLs."""
    guide = task.get('before_you_go') or {}
    rules = {c['rule_id'] for c in guide.get('citations') or []
             if c.get('field') == field and c.get('text') == text}
    return list(dict.fromkeys(url for source in task.get('sources') or []
                              if source.get('rule_id') in rules
                              and (url := safe_url(source.get('url')))))


def _due_links(task: dict) -> str:
    rule_id = (task.get('due') or {}).get('rule_id')
    return ''.join(f' [Source ↗]({url})' for source in task.get('sources') or []
                   if source.get('rule_id') == rule_id and (url := safe_url(source.get('url'))))


def _fact_tags(task: dict, field: str, text: str) -> str:
    return _source_tags(_fact_urls(task, field, text))


def _fact_links(task: dict, field: str, text: str) -> str:
    # Checkbox and alert labels support Markdown links, rather than raw HTML.
    return ''.join(f' [Source ↗]({url})' for url in _fact_urls(task, field, text))


def _source_rows(sources: list[dict]) -> str:
    return _source_tags([source.get('url') for source in sources])


def _preview_group(group: dict, kind: str) -> str:
    """One task in the preview: its title and status, then its own documents."""
    task = group['task']
    items = ''.join(
        f'<li><span>{esc(doc)}{_fact_tags(task, "required_documents", doc)}'
        + (f'<small>Also needed for: {esc(", ".join(group["shared"][doc]))}</small>'
           if doc in group['shared'] else '') + '</span></li>'
        for doc in group['documents'])
    docs = (f'<ul class="fly-docs">{items}</ul>' if items
            else '<p class="fly-muted">No document list on file. Confirm with the office.</p>')
    return (f'<section class="fly-group"><div class="fly-group-head"><span class="fly-group-kind">'
            f'{esc(kind)}</span><span class="fly-group-title">{esc(task["title"])}</span>'
            f'{_pill(task["status"])}</div>{docs}</section>')


@st.dialog('Before you go', width='medium')
def _prereq_dialog(task: dict, by_id: dict) -> None:
    """Quick look at one task: it first, then each prerequisite with its own documents."""
    st.html(f'<h3 class="fly-sheet-title">{esc(task["title"])}</h3>')
    groups = document_groups(task, by_id)
    sections = [_preview_group(groups[0], 'Selected step'),
                *(_preview_group(group, 'Needs first') for group in groups[1:])]
    if len(groups) == 1:
        sections.append('<p class="fly-muted">No other step has to come first.</p>')
    st.html(f'<div class="fly-sheet"><div class="fly-needs">{"".join(sections)}</div></div>')
    _task_action_links(task)
    _office_hours(task, st.session_state['flyover_data']['as_of'])
    if st.button('Open full checklist', key='flyover_prereq_full', type='primary',
                 width='stretch'):
        go('checklist', task['id'])
        st.rerun()


def _tour(page: str) -> None:
    """Send the spotlight tour once per session (and again on Settings → Replay tutorial).

    The browser remembers a finished or skipped tour for the tab (sessionStorage), so a sent
    tour that was already seen doesn't show again. Nothing here calls the API.
    render_app calls this after every view (and on sign-in) with the current destination;
    today's steps cover Workflow and readiness only (per-page steps: guide Part 2).
    """
    if page != 'workflow':
        return
    replay = st.session_state.pop('flyover_tour_replay', False)
    if st.session_state.get('flyover_tour_sent') and not replay:
        return
    st.session_state['flyover_tour_sent'] = True
    with st.container(key='fly_tour'):
        st.iframe(tour_script(replay, bool(st.session_state.get('flyover_reduce_motion'))),
                  height=1)


def _scroll(target: str) -> None:
    """Streamlit keeps the scroll position between pages; move it where the click meant to go."""
    smooth = 'auto' if st.session_state.get('flyover_reduce_motion') else 'smooth'
    with st.container(key='fly_scroll'):
        st.iframe(f'''<script>
setTimeout(() => {{
  const doc = window.parent.document, main = doc.querySelector('[data-testid="stMain"]');
  if (!main) return;
  const target = {json.dumps(target)};
  let top = 0;
  if (target === 'airshow') {{
    const runway = doc.querySelector('.fly-runway'), box = runway && runway.getBoundingClientRect();
    const tall = box && box.height > main.clientHeight * 1.5;
    const stage = doc.querySelector('.fly-stage'), stageH = stage ? stage.offsetHeight : 0;
    // Land with the Airshow title near the top and the form just below it.
    const reveal = doc.querySelector('.fly-reveal');
    if (box && tall) top = main.scrollTop + box.top + box.height - main.clientHeight + 4 + stageH / 2 - 170;
    else if (reveal) top = main.scrollTop + reveal.getBoundingClientRect().top - 90;
  }} else if (target === 'checklist') {{
    const el = doc.querySelector('.st-key-fly_checklist');
    if (el) top = main.scrollTop + el.getBoundingClientRect().top - 90;
  }}
  main.scrollTo({{top: Math.max(0, top), behavior: target === 'top' ? 'auto' : '{smooth}'}});
}}, 250);
</script>''', height=1)


def _switch_checklist(task_id: str) -> None:
    """Previous / Next task: open that task here and bring its title back into view."""
    _select_task(task_id)
    st.session_state['flyover_scroll'] = 'checklist'


def _checklist_page(data: dict, api_url: str) -> None:
    """One task's page: back to the route, the task itself, then Previous / Next task in
    the route's own order (no task selector: the route is where tasks are chosen)."""
    tasks = data['workflow']
    if not tasks:
        st.info('No workflow steps are available yet.')
        return
    by_id = {task['id']: task for task in tasks}
    order = [task['id'] for _, _, items in _route_groups(tasks) for task in items]
    task_id = selected_task_id(tasks)
    with st.container(key='fly_checklist'):
        st.button('Back to your route', key='fly_cl_back', icon=':material/west:',
                  type='tertiary', on_click=go, args=('workflow',))
        _checklist(data, by_id[task_id], api_url)
        index = order.index(task_id) if task_id in order else 0
        with st.container(key='fly_cl_pager'):
            before, after = st.columns(2)
            if index > 0:
                with before:
                    st.button('Previous task', key='fly_cl_prev', icon=':material/arrow_back:',
                              on_click=_switch_checklist, args=(order[index - 1],))
                    st.caption(by_id[order[index - 1]]['title'])
            if index < len(order) - 1:
                with after:
                    st.button('Next task', key='fly_cl_next', icon=':material/arrow_forward:',
                              on_click=_switch_checklist, args=(order[index + 1],))
                    st.caption(by_id[order[index + 1]]['title'])
    if (opened := st.session_state.pop('flyover_prereq_open', None)) in by_id:
        _prereq_dialog(by_id[opened], by_id)

def _updates() -> None:
    """Updates and credits. Guide Part 2 adds flyover_about.py (Planned updates, Credits)."""
    st.button('Back to your route', key='fly_updates_back', icon=':material/west:',
              type='tertiary', on_click=go, args=('workflow',))
    with st.container(key='fly_updates'):
        st.subheader('Updates and credits')
        st.caption('Planned updates and the full credits list are on their way to this page.')
        st.link_button('Read the project credits', CREDITS_URL, icon=':material/open_in_new:')




def _keep_handoff_email() -> None:
    st.session_state['flyover_handoff_email'] = st.session_state['flyover_handoff_email_widget']


def _profile_page(data: dict) -> None:
    """The profile dashboard: this session's answers, progress and handoff choices."""
    profile, tasks = data['student_profile'], data['workflow']
    st.button('Back to Workflow and readiness', key='flyover_profile_back', on_click=go,
              args=('workflow',),
              icon=':material/west:', type='tertiary')
    with st.container(key='fly_profile_page'):
        st.subheader('Your profile')
        account = st.session_state.get('flyover_account')
        st.caption('Signed in as ' + masked(account['email']) if account
                   else 'Demo visitor · a sample student, no account')
        arrival = date.fromisoformat(profile['arrival_date'])
        days = (date.fromisoformat(data['as_of']) - arrival).days
        since = f'{days} days ago' if days >= 0 else f'in {-days} days'
        # "3 days ago" is counted from the workflow's date, so that date is shown too.
        facts = [('Walkthrough date', long_date(data['as_of'])),
                 ('School', profile['institution']), ('Visa type', profile['visa_type']),
                 ('Arrival date', f'{arrival:%B} {arrival.day}, {arrival.year} · {since}'),
                 ('Program start date', long_date(profile['program_start_date'])
                  if profile.get('program_start_date') else 'Not given'),
                 ('Student type', STUDENT_TYPES.get(profile.get('student_type'), 'Not given')),
                 ('Has an SSN', 'Yes' if profile['has_ssn'] else 'No'),
                 ('On-campus job', {True: 'Yes', False: 'No'}.get(profile.get('has_campus_job'),
                                                                  'Not given')),
                 ('From the DMV', DMV_GOALS.get(profile.get('dmv_goal'))),
                 ('Enrollment term', ENROLLMENT_TERMS.get(profile.get('enrollment_term'))),
                 ('Enrollment priority', ENROLLMENT_PRIORITIES.get(profile.get('enrollment_priority'))),
                 ('Enrollment date', date.fromisoformat(profile['enrollment_date']).strftime('%B %d, %Y')
                  if profile.get('enrollment_date') else 'Not given')]
        st.html('<dl class="fly-facts">' + ''.join(
            f'<dt>{esc(label)}</dt><dd>{esc(value)}</dd>' for label, value in facts) + '</dl>')
        st.button('Edit in Profile setup', key='flyover_profile_edit', on_click=_start_editing,
                  icon=':material/edit:')
    with st.container(key='fly_profile_progress'):
        st.subheader('Progress')
        columns = st.columns(4)
        for column, status in zip(columns, ('Completed', 'In Progress', 'Ready', 'Blocked'),
                                  strict=True):
            column.metric(status, sum(task['status'] == status for task in _counted(tasks)))
        if upcoming := active_task(tasks):
            st.markdown(f'**Next step:** {upcoming["title"]}')
            st.button('Open its checklist', key='flyover_profile_next', type='primary',
                      on_click=go, args=('checklist', upcoming['id']))
        else:
            st.success('Every step is completed.')
    with st.container(key='fly_profile_more'):
        st.subheader('Free times and handoffs')
        windows = _windows()
        st.write('Free times: ' + (describe_windows(windows) if windows else
                                   'none yet. Add them under the appointment notice on page 1.'))
        # Streamlit forgets a widget's value once it's off screen, so the choice is copied to
        # its own key (like Settings' toggles) and survives going back to the other pages.
        st.toggle('Include my email in handoffs', key='flyover_handoff_email_widget',
                  value=bool(st.session_state.get('flyover_handoff_email')),
                  on_change=_keep_handoff_email,
                  help='Adds your email under your name in the email Flyover writes for you. '
                       'Off by default; it never goes to the AI and nothing is sent.')
    st.caption('Everything here lives in this browser session. Sign out (in Settings) clears it.')


# Who to talk to when a task names no office, and which suggested questions fit each task.
TASK_CONTACTS = {'task_bank_account': 'the bank', 'task_ssn_application': 'the Social Security office',
                 'task_i94_retrieval': 'U.S. Customs and Border Protection (CBP)',
                 'task_sevis_fee': 'the SEVP Response Center',
                 'task_proof_of_residency': 'California DMV'}
TASK_PROFESSIONAL = {'task_dmv_id': 'DMV clerk', 'task_dmv_driver_license': 'DMV clerk',
                     'task_proof_of_residency': 'DMV clerk', 'task_bank_account': 'Bank officer',
                     'task_school_checkin': 'School DSO (international office)',
                     'task_confirm_sevis_active': 'School DSO (international office)'}
EMAIL = re.compile(r'[\w.+-]+@[\w-]+\.[\w.-]+')


def _task_email(task: dict) -> str | None:
    """An email address the task's own sourced text gives for the office, if any."""
    guide = task.get('before_you_go') or {}
    texts = [step['text'] for step in task.get('steps') or []] + (guide.get('warnings') or []) \
        + [guide.get(f) or '' for f in ('phone', 'appointment_rules')]
    found = next((m.group().rstrip('.') for t in texts if (m := EMAIL.search(t))), None)
    return found


def _handoff_state(task_id: str) -> dict:
    return st.session_state.setdefault('flyover_handoffs', {}).setdefault(
        task_id, {'message': '', 'presets': [], 'answers': [], 'pending': [], 'result': None,
                  'note': None})


def _reset_handoff(task_id: str) -> None:
    st.session_state.setdefault('flyover_handoffs', {}).pop(task_id, None)
    st.session_state.pop(f'fly_ho_presets:{task_id}', None)


def _load_sample(task_id: str) -> None:
    """See an example: a conversation written in advance, shown without calling the API."""
    sample = handoff_ai.sample_for(task_id)
    result = dict(sample['result'])
    if result['topic_en'] == 'this step':  # the generic sample names the student's own step
        task = next((t for t in st.session_state['flyover_data']['workflow']
                     if t['id'] == task_id), None)
        result['topic_en'] = f'the step "{task["title"]}"' if task else 'this step'
    st.session_state.setdefault('flyover_handoffs', {})[task_id] = {
        'message': sample['message'], 'presets': [], 'pending': [], 'note': None,
        'answers': [{'question': sample['follow_up'], 'answer': sample['answer']}],
        'result': result}


def _ask_handoff(api_url: str, data: dict, task: dict, office: str, text: str) -> None:
    """Send what the student wrote (a first message or an answer) and keep the reply."""
    state = _handoff_state(task['id'])
    if state['pending']:
        state['answers'].append({'question': ' / '.join(state['pending']), 'answer': text})
    else:
        state['message'] = text
        state['presets'] = list(st.session_state.get(f'fly_ho_presets:{task["id"]}') or [])
    try:
        with st.spinner('Writing your English…'):
            reply = client.request_handoff(api_url, data, task['id'], office, state['message'],
                                           state['presets'], state['answers'])
    except (requests.RequestException, ValueError):
        reply = {'status': 'error', 'message': 'Could not write the handoff right now. Try again.'}
    state['pending'], state['note'] = [], None
    if reply['status'] == 'ask':
        state['pending'] = reply['follow_up']
    elif reply['status'] == 'ready':
        state['result'] = reply
    else:
        state['note'] = reply.get('message')
        if state['answers'] and reply['status'] == 'rephrase':
            state['answers'].pop()  # let them answer that question again, without the details


def _handoff_result(data: dict, task: dict, office: dict | None, office_name: str,
                    result: dict) -> None:
    """The English, three ways: phone, in person and email. Plain code around the points."""
    profile = data['student_profile']
    school_office = bool(office and profile.get('school_id')
                         and office['office_id'].startswith(profile['school_id'] + '_'))
    morning = datetime.now(PACIFIC).hour < 12
    greeting = st.segmented_control(
        'Time of day', ['Good morning', 'Good afternoon'], key=f'fly_ho_greet:{task["id"]}',
        default='Good morning' if morning else 'Good afternoon') or 'Good morning'
    if result.get('dso'):
        st.warning('Questions about immigration status or work authorization go to your DSO. '
                   'This script asks to speak with one; explain your question to them.')
    phone, in_person, email = st.tabs(['📞 Phone', '🧑‍💼 In person', '✉️ Email'])
    institution = profile['institution']
    with phone:
        number = (task.get('before_you_go') or {}).get('phone')
        if (tel := phone_link(number)):
            st.markdown(f'Call [{number}]({tel}) and read this out:')
        st.code(handoff_ai.spoken_script(result, institution=institution, greeting=greeting,
                                         in_person=False, school_office=school_office),
                language=None, wrap_lines=True)
        with st.expander('If you get stuck', icon=':material/support_agent:'):
            st.markdown('\n'.join(f'- {phrase}' for phrase in handoff_ai.PHRASES))
    with in_person:
        st.caption('At the desk, say this. Check the office calendar on the task page first.')
        st.code(handoff_ai.spoken_script(result, institution=institution, greeting=greeting,
                                         in_person=True, school_office=school_office),
                language=None, wrap_lines=True)
    with email:
        account = st.session_state.get('flyover_account') or {}
        contact = (account.get('email') if st.session_state.get('flyover_handoff_email')
                   else '') or ''
        subject, body = handoff_ai.email_parts(result, institution=institution,
                                               office=office_name, school_office=school_office,
                                               contact=contact)
        to = _task_email(task)
        st.markdown(f'**To:** {to}' if to else
                    "**To:** the office's email address (check its official page)")
        st.markdown('**Subject**')
        st.code(subject, language=None, wrap_lines=True)
        st.markdown('**Message**')
        st.code(body, language=None, wrap_lines=True)
        st.link_button('Open in your email app', 'mailto:' + (to or '') + '?' + urlencode(
            {'subject': subject, 'body': body}, quote_via=quote), icon=':material/mail:')
    if result.get('language') and result['language'] != 'English':
        with st.expander(f'What this says in {result["language"]}', icon=':material/translate:'):
            st.markdown('\n'.join(f'{i}. {point}'
                                  for i, point in enumerate(result['points_back'], 1)))
    st.caption('Fill in every [box] yourself before you use it. Nothing is sent from Flyover.')


def _assistant(data: dict, api_url: str) -> None:
    """Talk to the office: the student writes in any language; Flyover asks what's missing,
    then gives English to read on the phone or at the desk, or to send as an email."""
    tasks = data['workflow']
    by_id = {task['id']: task for task in tasks}
    task = by_id.get(st.session_state.get(TASK_KEY)) or active_task(tasks) or tasks[0]
    st.button('Back to this task', key='fly_handoff_back', icon=':material/west:',
              type='tertiary', on_click=go, args=('checklist', task['id']))
    st.html(flight_scene(static=bool(st.session_state.get('flyover_reduce_motion'))))
    with st.container(key='fly_airshow'):
        st.subheader('Talk to the office')
        st.caption(f'For: {task["title"]}')
        st.info('Write what you want to ask in any language. Flyover writes it in English for '
                'a phone call, a visit or an email. Don’t type your name, student ID or any '
                'numbers: the English has [boxes] for them. Nothing is sent.')
        offices = task.get('offices') or []
        names = [office['name'] for office in offices] or [TASK_CONTACTS.get(task['id'],
                                                                             'the office')]
        office_name = names[0]
        if len(names) > 1:
            office_name = st.segmented_control('Who you’re contacting', names,
                                               key=f'fly_ho_office:{task["id"]}',
                                               default=names[0]) or names[0]
        else:
            st.markdown(f'**Who you’re contacting:** {office_name}')
        office = next((o for o in offices if o['name'] == office_name), None)
        state = _handoff_state(task['id'])
        if not state['message'] and not state['result']:
            suggestions = PROFESSIONALS[TASK_PROFESSIONAL.get(task['id'], OTHER_OFFICE)]
            st.pills('Suggested questions (tap to add)', suggestions, selection_mode='multi',
                     key=f'fly_ho_presets:{task["id"]}')
        with st.container(key='fly_ho_chat'):
            if state['message'] or state['presets']:
                with st.chat_message('user'):
                    st.markdown('\n'.join([*(f'- {p}' for p in state['presets']),
                                           state['message']]).strip())
            for turn in state['answers']:
                with st.chat_message('assistant', avatar=':material/flight:'):
                    st.markdown(turn['question'])
                with st.chat_message('user'):
                    st.markdown(turn['answer'])
            if state['pending']:
                with st.chat_message('assistant', avatar=':material/flight:'):
                    st.markdown('\n\n'.join(state['pending']))
            if state['note']:
                with st.chat_message('assistant', avatar=':material/flight:'):
                    st.markdown(state['note'])
            if state['result']:
                with st.chat_message('assistant', avatar=':material/flight:'):
                    st.markdown('Here is your English. Fill in the [boxes] yourself.')
                    if state['result'].get('mode') == 'demo':
                        st.caption('AI is off in this demo (no OpenAI key), so only English '
                                   'text and the suggested questions are used.')
                    elif state['result'].get('mode') == 'sample':
                        st.caption('Sample: this conversation was written in advance to show '
                                   'how Talk to the office works. Your own questions are '
                                   'written by the AI when it is switched on.')
                    _handoff_result(data, task, office, office_name, state['result'])
        if state['result'] or state['message']:
            st.button('Start over', key='fly_ho_reset', icon=':material/restart_alt:',
                      type='tertiary', on_click=_reset_handoff, args=(task['id'],))
        if not state['result']:
            placeholder = ('Answer in any language' if state['pending']
                           else 'Write your question in any language')
            if text := st.chat_input(placeholder, key=f'fly_ho_input:{task["id"]}',
                                     max_chars=handoff_ai.MAX_MESSAGE_CHARS):
                _ask_handoff(api_url, data, task, office_name, text)
                st.rerun()
            if (not state['message'] and st.session_state.get(f'fly_ho_presets:{task["id"]}')
                    and st.button('Write it with these questions', key='fly_ho_presets_only',
                                  type='primary')):
                _ask_handoff(api_url, data, task, office_name, '')
                st.rerun()
            if not state['message']:
                st.button('See an example', key='fly_ho_sample', icon=':material/play_circle:',
                          type='tertiary', on_click=_load_sample, args=(task['id'],),
                          help='A sample conversation written in advance, in Spanish. No AI.')


def render_app() -> None:
    st.set_page_config(page_title='Flyover · Your next chapter', page_icon='✈', layout='wide',
                       initial_sidebar_state='collapsed')
    api_url = os.getenv('API_URL', 'http://localhost:8000').rstrip('/')
    st.html('<style>' + (ASSETS / 'style.css').read_text() + '</style>')
    if st.session_state.get('flyover_reduce_motion'):
        st.html('<style>' + (ASSETS / 'reduce-motion.css').read_text() + '</style>')
    elif st.session_state.get('flyover_pause_banner'):
        st.html('<style>.flyover-slide{animation-play-state:paused!important}</style>')
    # The launcher's logo comes from our own committed SVG; the rest of its look is in style.css.
    st.html('<style>.st-key-flyover_ai [data-testid="stPopoverButton"]{background-image:url('
            + svg_asset('ai-help-icon.svg') + ')!important}</style>')
    # The demo notice comes before any API call, so it shows on the first screen, every page,
    # and also when loading fails. It never depends on is_mock: the live engine computes this
    # historical demo with is_mock false.
    with st.container(key='fly_demo_notice'):
        st.html(notice_html())
    if not entered():
        # The first screen: "Try the CRC demo", or the visitor's own details.
        render_signin(api_url)
        _tour('signin')
        return
    # One page id, normalised once, drives the header and the dispatch below.
    page = st.session_state['flyover_page'] = destination(st.session_state.get('flyover_page'))
    panel = _header(page)
    if 'flyover_data' not in st.session_state:
        try:
            # No workflow kept for this session (a reload, say): rebuild the demo student's
            # on the scenario date.
            st.session_state['flyover_data'] = client.start_demo(
                api_url, DEMO_PROFILE, SCENARIO_AS_OF.isoformat())
        except (requests.RequestException, ValueError):
            with panel:
                st.caption('Airshow can answer once your workflow has loaded.')
            st.error('Could not load your workflow. Check that the API is running and try again.')
            st.button('Retry', key='flyover_retry')
            st.stop()
    data = st.session_state['flyover_data']
    sync_profile_context(data['student_profile'])
    with panel:
        _chat(data, api_url, page)
    # Shown once per confirmed completion (set in _record_update), then consumed.
    boarding = st.session_state.pop('flyover_boarding', None)
    if page == 'workflow':
        _profile(data, api_url)
        # While the profile is being edited, the old route is hidden: it no longer matches.
        if not st.session_state.get(EDITING_KEY):
            if data.get('is_mock'):
                st.warning('Sample data. Do not rely on it.')
            _workflow(data, api_url, boarding)
    else:
        _status_feedback(data, boarding)
        if page == 'checklist':
            _checklist_page(data, api_url)
        elif page == 'profile':
            _profile_page(data)
        elif page == 'handoff':
            _assistant(data, api_url)
        elif page == 'updates':
            _updates()
    if target := st.session_state.pop('flyover_scroll', None):
        _scroll(target)
    _tour(page)
    with st.container(key='flyover_footer_links'):
        st.button('Updates and credits', key='flyover_footer_updates', type='tertiary',
                  on_click=go, args=('updates',))
    st.html('<footer class="flyover-footer">Flyover · A little preparation. A world of possibility.</footer>')
