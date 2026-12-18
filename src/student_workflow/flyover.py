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
import streamlit.components.v1 as components

from . import flyover_client as client
from . import handoff_ai
from .flyover_appointments import (
    HOURS_NOT_CONFIRMED,
    appointment_check,
    clock,
    day_status,
    hours_summary,
    short_clock,
    upcoming_closures,
    visit_hours,
)
from .flyover_art import (
    banner,
    clouds_html,
    flight_scene,
    logo,
    lowpoly_img,
    stylesheet,
    svg_asset,
)
from .flyover_calendar import calendar_file
from .flyover_checklist import (
    booking_link,
    booking_state,
    document_groups,
    next_unfinished,
    other_open_tasks,
    phone_link,
    revealed_steps,
    route_dates,
    search_offices,
    task_actions,
    task_number,
)
from .flyover_i18n import (
    LANGUAGES,
    day_heading,
    lang,
    language_picker,
    long_day,
    medium_day,
    month_year,
    short_day,
    step_text,
    t,
    task_title,
    translation_note,
    weekday,
)
from .flyover_route import (
    agenda_html,
    conflicts,
    conflicts_html,
    globe_html,
    icon_img,
    month_grid_html,
    world_map_html,
    world_pieces,
)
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
    school_directory,
    sign_out,
    step_label,
)
from .flyover_state import (
    active_task,
    due_note,
    task_queue,
)
from .flyover_tour import tour_script
from .frontend import safe_url, source_verified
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
    'welcome': 'Welcome',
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


# ---- Routing. The page is mirrored in the address bar (?page=checklist; the welcome page has
# no ?page=), and Streamlit adds a browser history entry each time it changes, so Back and
# Forward move between pages and a reload stays put. The session state is still the app's own
# record; the address only wins when it changed without us (Back, Forward, a pasted link).
URL_KEY = 'flyover_url_page'  # what this session last wrote to ?page= (None: no ?page=)


def _url_value(page: str) -> str | None:
    return None if page == 'welcome' else page


def route_from_url() -> None:
    """Follow the address bar when the browser changed it (Back/Forward) or on a first visit."""
    asked = st.query_params.get('page')
    if URL_KEY in st.session_state:
        if asked == st.session_state[URL_KEY]:
            return
    elif asked is None:
        return  # a first visit to the bare address: the usual first page
    st.session_state['flyover_page'] = destination(asked) if asked else 'welcome'
    st.session_state['flyover_scroll'] = 'top'


def write_url(page: str) -> None:
    """Put the page in the address bar. A change becomes a new browser history entry."""
    value = _url_value(page)
    if st.query_params.get('page') != value:
        if value is None:
            st.query_params.pop('page', None)
        else:
            st.query_params['page'] = value
    st.session_state[URL_KEY] = value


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


def settings() -> None:
    st.dialog(t('Flight settings'))(_settings_body)()


def _settings_body() -> None:
    st.html(notice_html())  # the dialog covers the page, so it carries the notice too
    st.caption(t('Make this space comfortable for you.'))
    def keep_preference(widget: str, preference: str) -> None:
        st.session_state[preference] = st.session_state[widget]
    st.markdown('**' + t('Language') + '**')
    language_picker('_settings')
    st.toggle(t('Reduce motion'), key='flyover_motion_widget',
              value=st.session_state.get('flyover_reduce_motion', False),
              on_change=keep_preference, args=('flyover_motion_widget', 'flyover_reduce_motion'),
              help=t('Turn off fades, banner crossfades, departure-board flips, the flight and map transitions.'))
    st.toggle(t('Pause travel banner'), key='flyover_pause_widget',
              value=st.session_state.get('flyover_pause_banner', False),
              on_change=keep_preference, args=('flyover_pause_widget', 'flyover_pause_banner'))
    st.caption(t('Your profile and checklist stay in this browser session. Nothing is uploaded.'))
    # The callback sets the flags (it runs however the dialog is redrawn); the rerun then
    # redraws the whole page, closing the dialog, so the tour can find page 1's controls.
    if st.button(t('Replay tutorial'), key='flyover_tour_replay_btn', icon=':material/school:',
                 on_click=_replay_tour):
        st.rerun()
    if not entered():
        # The welcome page: no profile or account yet, so nothing more to offer here.
        if st.button(t('Done'), key='flyover_settings_done', type='primary'):
            st.rerun()
        return
    account = st.session_state.get('flyover_account')
    st.caption(t('Signed in as {email}', email=masked(account['email'])) if account
               else t('Demo visitor · no account, nothing saved after you leave'))
    if st.button(t('Your profile'), key='flyover_settings_profile', icon=':material/badge:',
                 on_click=go, args=('profile',)):
        st.rerun()
    if st.button(t('Updates and credits'), key='flyover_settings_updates', icon=':material/info:',
                 on_click=go, args=('updates',)):
        st.rerun()
    if st.button(t('Sign out') if account else t('Leave the demo'), key='flyover_sign_out',
                 on_click=sign_out):
        st.rerun()
    if st.button(t('Done'), key='flyover_settings_done', type='primary'):
        st.rerun()


def _header(page: str):
    """The sticky header. Returns the AI Help dropdown, filled once the workflow has loaded.

    Order: logo (home: the welcome page), AI Help, Settings. Other pages are reached where they
    belong: a task from its route stop, the profile from the profile bar or Settings, the
    office handoff from a task, Updates and credits from Settings and the footer.
    """
    with st.container(key='flyover_header'):
        brand, ai, language, gear = st.columns([6.4, 1, 1, 1], vertical_alignment='center')
        with brand, st.container(key='flyover_home_box'):
            st.image(logo(), width=185)
            # A see-through button over the logo (style.css), named for screen readers. The
            # logo is the way home: the welcome page, signed in or not.
            st.button(t('Back to the home page'), key='flyover_home', on_click=go,
                      args=('welcome',))
        with ai:
            # A dropdown anchored under the logo (not a page jump, not a modal). Its label is the
            # accessible name; CSS shows the AI Help logo in its place.
            panel = st.popover(t('AI Help'), key='flyover_ai',
                               help=t('Ask Airshow about the step you are on'))
        with language, st.popover(LANGUAGES[lang()], key='flyover_lang_menu',
                                  icon=':material/translate:',
                                  help=t('Choose the language of this site')):
            language_picker('_header')
        with gear:
            if st.button(t('Settings'), icon=':material/settings:', key='flyover_settings',
                         help=t('Settings and motion preferences')):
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


@st.fragment
def _chat(data: dict, api_url: str, page: str) -> None:
    """The AI Help dropdown: a live chat on POST /assistant, separate from the handoff.

    A fragment: Send and Clear conversation rerun only this dropdown, not the whole page
    (banner, map, tables). That is safe because a question never changes the workflow; it
    only reads it. Anything that does change it (status, profile, navigation) is outside and
    reruns the full app, which calls this again with the new data.
    """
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
    kind = {'new': t('New student'), 'transfer': t('Transfer student')}.get(
        profile.get('student_type') or 'new')
    parts = [profile['institution'], profile['visa_type'], kind,
             t('Arrives {date}', date=long_day(profile['arrival_date']))]
    if profile.get('program_start_date'):
        parts.append(t('Program starts {date}', date=long_day(profile['program_start_date'])))
    return ' · '.join(parts)


def _profile(data: dict, api_url: str) -> None:
    profile = data['student_profile']
    if st.session_state.pop('flyover_clear_reset_confirmation', False):
        st.session_state['flyover_new_profile'] = False
    if not st.session_state.get(EDITING_KEY):
        with st.container(key='flyover_profile_bar'):
            text, action = st.columns([4, 1], vertical_alignment='center')
            with text:
                st.html(f'<div class="fly-profile-bar"><span class="label">{esc(t("Your profile"))}</span>'
                        f'<span class="facts">{esc(_profile_summary(profile))}</span></div>')
            with action:
                st.button(t('Edit profile'), key='flyover_profile_edit_open', icon=':material/edit:',
                          on_click=_start_editing)
                st.button(t('View profile'), key='flyover_profile_view', icon=':material/badge:',
                          type='tertiary', on_click=go, args=('profile',))
        return
    with st.container(key='flyover_hero'):
        st.html(banner())
        left, _ = st.columns([.95, 1.25], gap='large')
        with left, st.container(key='flyover_profile'):
            st.html(f'<span class="fly-chip">{esc(t("Edit profile"))}</span>')
            st.subheader(t('Profile setup'))
            st.caption(t('Change your answers, then generate a new route. Your current route '
                       'stays as it is until you do.'))
            try:
                directory = school_directory(api_url)
            except (requests.RequestException, ValueError):
                st.error(t('School search is unavailable. Your current workflow is unchanged.'))
                if st.button(t('Retry school directory'), key='flyover_retry_schools'):
                    st.rerun()
                return
            schools = {school['school_id']: school for school in directory}
            school_ids = list(schools) + [None]
            selected = profile.get('school_id')
            default = school_ids.index(selected) if selected in school_ids else len(school_ids) - 1
            draft = st.session_state.get('flyover_profile_draft')
            if draft is None:
                _profile_step_one(profile, schools, school_ids, default)
            else:
                _profile_step_two(data, api_url, profile, schools, draft)
            st.caption(t('No names, document numbers or uploads. Your profile stays in this session.'))
            st.button(t('Cancel and keep my route'), key='flyover_profile_cancel', type='tertiary',
                      icon=':material/close:', on_click=_stop_editing)


def _profile_step_one(profile: dict, schools: dict, school_ids: list, default: int) -> None:
    """The questions every school shares. "Next" keeps them for the school's own step."""
    saved = st.session_state.get('flyover_profile_saved') or profile
    if 'school_id' in saved and saved['school_id'] in school_ids:
        default = school_ids.index(saved['school_id'])
    with st.form('flyover_profile_form', border=False):
        step_label(1, 'About your arrival')
        st.caption(t(F1_ONLY))
        school_id = st.selectbox(t('School'), school_ids, index=default,
            format_func=lambda key: schools[key]['institution'] if key else t('My school is not listed'),
            key='flyover_school')
        answers = arrival_fields('flyover', saved, profile['arrival_date'])
        submitted = st.form_submit_button(t('Next'), type='primary', width='stretch',
                                          icon=':material/arrow_forward:')
    if submitted:
        if answers['arrival_date'] is None:
            st.warning(t('Choose your arrival date first.'))
            return
        draft = {'school_id': school_id, 'visa_type': VISA_TYPE, **arrival_draft(answers)}
        st.session_state['flyover_profile_draft'] = st.session_state['flyover_profile_saved'] = draft
        st.rerun()


def _profile_step_two(data: dict, api_url: str, profile: dict, schools: dict, draft: dict) -> None:
    """The chosen school's enrollment questions, then generate the workflow."""
    school_id = draft['school_id']
    institution = schools[school_id]['institution'] if school_id in schools else t('School not listed')
    # The student's current answers carry over only when the school stays the same.
    defaults = profile if profile.get('school_id') == school_id else {}
    with st.form('flyover_profile_enrollment_form', border=False):
        step_label(2, 'School enrollment')
        arrival_summary(draft, institution)
        term, priority, enrolled = enrollment_fields('flyover', school_id, institution, defaults)
        has_progress = bool(profile.get('completed_tasks') or profile.get('awaiting_reply'))
        reset = st.checkbox(t('Start fresh and clear current progress'), key='flyover_new_profile')
        back, generate = st.columns([1, 2])
        with back:
            went_back = st.form_submit_button(t('Back'), width='stretch', icon=':material/arrow_back:')
        with generate:
            submitted = st.form_submit_button(t('Generate workflow'), type='primary', width='stretch')
    if went_back:
        st.session_state.pop('flyover_profile_draft', None)
        st.rerun()
    if not submitted:
        return
    if has_progress and not reset:
        st.warning(t('Confirm “Start fresh” to apply a new profile. Your current progress has been kept.'))
        return
    changes = {**profile_answers(draft), 'institution': institution,
               'enrollment_date': enrolled.isoformat() if enrolled else None,
               'enrollment_term': term, 'enrollment_priority': priority}
    try:
        # The spinner is the feedback; the page itself no longer dims.
        with st.spinner(t('Building your workflow…')):
            # The workflow's date (the scenario), never the API's today.
            result = client.generate_workflow(api_url, profile, changes, as_of=data['as_of'])
    except (requests.RequestException, ValueError):
        st.error(t('Could not generate your workflow. Your progress has been kept. Try again.'))
        return
    st.session_state['flyover_data'] = result
    st.session_state['flyover_clear_reset_confirmation'] = True
    for key in (TASK_KEY, 'flyover_handoff',
                'flyover_map_done', 'flyover_celebrate', 'flyover_status_error',
                'flyover_email', 'flyover_resolve_error', 'flyover_popup_history',
                'flyover_chat_error', WAITING_KEY, 'flyover_next_offer',
                'flyover_reopen_block', 'flyover_boarding',
                'flyover_profile_draft', 'flyover_profile_saved', EDITING_KEY):
        st.session_state.pop(key, None)
    for key in list(st.session_state):
        if key.startswith('flyover_doc:'):
            del st.session_state[key]
    st.session_state['flyover_flash'] = t('Your new workflow is ready to explore.')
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
        st.session_state['flyover_status_error'] = t(SAVE_FAILED)  # the old status stays shown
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
        st.session_state['flyover_status_error'] = t('Could not reopen this step. Your progress '
                                                     'has been kept. Try again.')
        return
    _record_update(task, result, api_url)


def _note_waiting(result: dict) -> None:
    """Remember the day each step started waiting on an office ("Waiting since Dec 2").

    Call it before the new answer replaces st.session_state['flyover_data']. Only a change
    made in this session gets a date; a step that was already waiting shows no date.
    """
    since = st.session_state.setdefault(WAITING_KEY, {})
    before = {item['id']: item['status'] for item in st.session_state['flyover_data']['workflow']}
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
            'done': task_title(task), 'next': task_title(upcoming) if upcoming else None,
            'next_id': upcoming['id'] if upcoming else None}
        if upcoming:
            st.session_state['flyover_next_offer'] = upcoming['id']
        st.session_state['flyover_flash'] = (
            t('{title} completed. Next: {next}', title=task_title(task), next=task_title(upcoming))
            if upcoming else t('All steps completed. Your route is assembled!'))
        if api_url and not _cancel_task_reminders(api_url, task['id']):
            st.session_state['flyover_flash'] += (
                ' ' + t('A reminder for this step could not be cancelled and may still arrive.'))
    elif task['status'] == 'Completed' and returned['status'] != 'Completed':
        st.session_state['flyover_flash'] = t('{title} reopened. Status: {status}.',
                                              title=task_title(task),
                                              status=t(STATUS_LABELS[returned['status']]))
    else:
        st.session_state['flyover_flash'] = t('Status saved: {status}.',
                                              status=t(STATUS_LABELS[returned['status']]))
    return returned


def _status_control(data: dict, task: dict, api_url: str, widget: str, *,
                    resolve: bool = False, checklist_link: bool = False,
                    leading=None, trailing=None, done_last: bool = False) -> None:
    """The status buttons every surface uses (the open stop and the Checklist tab), in one
    row, each surface with its own widget keys. The status itself is shown as a label beside
    the title (_state_chip), not here; `leading` and `trailing` add the surface's own buttons
    before and after. done_last (the open stop on the route): Mark as done is a secondary
    button at the far right of the row, after the surface's own buttons.

    To do / Waiting on office: "Mark as done" and "Waiting on office" (or "Waiting · Undo").
    Locked: which step comes first (and the blocker action when resolve=True).
    Done: Undo, which reopens the step.
    """
    status = task['status']

    def mark_done() -> None:
        st.button(t('Mark as done'), key=widget + ':done', type='secondary' if done_last else 'primary',
                  icon=':material/check:', on_click=_set_status,
                  args=(api_url, task['id'], 'Completed'),
                  help=t('Completion is self-reported; prerequisites are enforced by the API.'))

    with st.container(key=widget + '_row', horizontal=True, vertical_alignment='center'):
        if leading:
            leading()
        if status in ('Ready', 'In Progress'):
            if not done_last:
                mark_done()
            waiting = status == 'In Progress'
            st.button(t('Waiting · Undo') if waiting else t('Waiting on office'), key=widget + ':wait',
                      icon=':material/undo:' if waiting else ':material/hourglass_top:',
                      on_click=_set_status,
                      args=(api_url, task['id'], 'Ready' if waiting else 'In Progress'),
                      help=(t('Moves this step back to To do.') if waiting else
                            t('Press this after you contact the office and are waiting for a reply.')))
        elif status == 'Blocked':
            by_id = {item['id']: item for item in data['workflow']}
            needs = [task_title(by_id[key]) for key in task.get('prerequisites') or []
                     if key in by_id and by_id[key]['status'] != 'Completed']
            st.caption(t('Do “{steps}” first.', steps='”, “'.join(needs)) if needs
                       else t('Something has to happen first. The checklist says what.'))
            if checklist_link:
                st.button(t('Open checklist'), key=widget + ':open', type='tertiary',
                          icon=':material/checklist:', on_click=go, args=('checklist', task['id']))
        else:
            st.button(t('Undo'), key=widget + ':reopen', icon=':material/undo:',
                      on_click=_reopen, args=(api_url, task['id']),
                      help=t('Moves this step back out of your completed list.'))
        if trailing:
            trailing()
        if done_last and status in ('Ready', 'In Progress'):
            st.space('stretch')
            mark_done()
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
            names = ', '.join(task_title(item) for item in needing)
            st.warning(t('{title} can’t be reopened yet: {names} depends on it and is completed. '
                         'Reopen {names} first.', title=task_title(task), names=names))
            for item in needing:
                st.button(t('Go to {title}', title=task_title(item)), key='flyover_reopen_dep:' + item['id'],
                          on_click=_select_task, args=(item['id'],), icon=':material/east:')
    offer = st.session_state.get('flyover_next_offer')
    if offer in by_id and offer != st.session_state.get(TASK_KEY) \
            and by_id[offer]['status'] != 'Completed':
        st.button(t('Next suggested: {title}', title=task_title(by_id[offer])), key='flyover_take_next',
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
    spaced = ' ' in text or not any(ord(char) > 0x2E80 for char in text)
    for word in (text.split(' ') if spaced else list(text)):
        letters = []
        for char in word:
            letters.append(f'<span class="flap" style="--i:{index}">{esc(char)}</span>')
            index += 1
        words.append('<span class="word">' + ''.join(letters) + '</span>')
        index += 1
    return (' ' if spaced else '').join(words)


def _boarding_board(event: dict) -> str:
    """The departures board shown once, right after the API confirms a task is Completed.

    Screen readers hear one sentence (role=status); the flipping letters are hidden from them.
    With reduce motion the letters simply appear (style.css and reduce-motion.css).
    """
    done, upcoming = event['done'], event['next']
    rows = [(t('Departed'), '✓ ' + done),
            (t('Now boarding'), upcoming) if upcoming else (t('Arrived'), t('All steps completed'))]
    spoken = t('{title} completed.', title=done) + ' ' + (
        t('Now boarding: {title}.', title=upcoming) if upcoming else t('All steps completed.'))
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


def _office_link(office: dict) -> str:
    """'View <office> hours source': the office's own page from the rules file, underlined.

    A missing or unsafe URL gives plain text, so a bad link never becomes clickable.
    """
    label = esc(f'View {office["name"]} hours source')
    if link := safe_url(office.get('source_url')):
        return (f'<a class="fly-office-src" href="{esc(link)}" target="_blank" '
                f'rel="noopener noreferrer">{label}</a>')
    return f'<span class="fly-office-src">{label}</span>'


def _step_label(task: dict, tasks: list[dict]) -> str:
    """'Step 03 of 08 · Now boarding': numbered by progress (completed, then the queue)."""
    if task['status'] == 'Completed':
        return t('Completed · Reopen it from the status control')
    queue, counted = task_queue(tasks), _counted(tasks)
    done = sum(item['status'] == 'Completed' for item in counted)
    position = next((i for i, item in enumerate(queue) if item['id'] == task['id']), 0)
    where = t('Now boarding') if position == 0 else t('Later in your route')
    return t('Step {number} of {total} · {where}', number=f'{done + position + 1:02d}',
             total=f'{len(counted):02d}', where=where)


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
    groups = [(heading, note, [item for item in queue if item['status'] == status])
              for status, heading, note in ROUTE_GROUPS]
    groups.append(('Done', '', [item for item in tasks if item['status'] == 'Completed']))
    groups.append(('Skipped', 'Not counted in your progress. Add a step back any time.',
                   [item for item in tasks if item.get('skipped') and item['status'] != 'Completed']))
    return [group for group in groups if group[2]]


def _counted(tasks: list[dict]) -> list[dict]:
    """The steps progress counts: every one the student has not skipped."""
    return [item for item in tasks if not item.get('skipped')]


def _skip(api_url: str, task_id: str, skipped: bool) -> None:
    """Skip (or add back) callback. The API's answer replaces the workflow."""
    data = st.session_state['flyover_data']
    task = next((item for item in data['workflow'] if item['id'] == task_id), None)
    if task is None:
        return
    try:
        result = client.set_skipped(api_url, data, task_id, skipped)
    except (requests.RequestException, ValueError):
        st.session_state['flyover_status_error'] = t(SAVE_FAILED)
        return
    st.session_state['flyover_data'] = result
    st.session_state.pop('flyover_status_error', None)
    if skipped:
        # Open the next step to do; the skipped one waits at the bottom of the route.
        upcoming = active_task(result['workflow'])
        st.session_state[TASK_KEY] = upcoming['id'] if upcoming else None
        st.session_state['flyover_flash'] = t('Skipped: {title}. Add it back any time from the '
                                              'bottom of your route.', title=task_title(task))
    else:
        st.session_state[TASK_KEY] = task_id
        st.session_state['flyover_flash'] = t('Added back: {title}.', title=task_title(task))



STOP_STYLE = {'Completed': 'done', 'Blocked': 'blocked', 'In Progress': 'waiting', 'Ready': 'ready'}
SKIP_HELP = ('Leave this step out of your route and progress. Only Recommended and Optional '
             'steps can be skipped. You can add it back from the bottom of your route.')


def _stop_extras(task: dict) -> str:
    """Small-step progress and the student's appointment, as chips beside a stop."""
    chips = ''
    ticked, total = step_progress(task)
    if total and task['status'] != 'Completed':
        chips += f'<span class="fly-soft">{esc(t("{ticked}/{total} steps", ticked=ticked, total=total))}</span>'
    if (appt := _appointment_text(task['id'])) and task['status'] != 'Completed':
        chips += f'<span class="fly-appt">📅 {esc(appt)}</span>'
    return chips


# A wait a rule asks for after another step, which no date in the profile can give yet:
# SSA suggests waiting 48 hours after reporting to school before applying for an SSN.
WAIT_AFTER = {'rule_ssa_f1_ssn_wait': ('task_school_checkin',
                                       'Start 2 days after you report to school')}
DUE_NEEDS = {'program_start_date': 'Due: add your I-20 program start date in Profile',
             'enrollment_term': 'Due: choose your enrollment term in Profile',
             'enrollment_date': 'Due: add your enrollment date in Profile'}


def _start_text(task: dict, by_id: dict) -> tuple[str, str]:
    """(css, words) for when a step can start, only from the API's blockers and our rules."""
    missing = [key for key in task.get('missing_prerequisites') or [] if key in by_id]
    cited = {source['rule_id'] for source in task.get('sources') or []}
    wait = next((WAIT_AFTER[rule] for rule in WAIT_AFTER if rule in cited), None)
    unlocks = [b['unlocks_on'] for b in task.get('blockers') or [] if b.get('unlocks_on')]
    when = short_day(max(unlocks)) if unlocks else ''
    steps = '”, “'.join(task_title(by_id[key]) for key in missing)
    if wait and wait[0] in missing:
        if when:
            return 'locked', t('🔒 Start {date}, 2 days after “{steps}”', date=when, steps=steps)
        return 'locked', t('🔒 Start 2 days after “{steps}”', steps=steps)
    if missing and when:
        return 'locked', t('🔒 Start {date}, after “{steps}”', date=when, steps=steps)
    if missing:
        return 'locked', t('🔒 Start after “{steps}”', steps=steps)
    if when:
        return 'locked', t('🔒 Start {date}', date=when)
    if task['status'] == 'Blocked':
        return 'locked', t('🔒 Not yet. The checklist says what comes first')
    if wait:
        return 'now', t(wait[1])
    return 'now', t('▶ Start now')


def _due_text(task: dict, as_of: str) -> str:
    """The due date as a badge, what to add to see it, or "No set deadline" (none on file)."""
    if badge := _due_badge(task, as_of):
        return badge
    needs = (task.get('due') or {}).get('needs')
    return f'<span class="due-none">{esc(t(DUE_NEEDS.get(needs, "No set deadline")))}</span>'


def _when_line(task: dict, by_id: dict, as_of: str) -> str:
    """'▶ Start now · Due Aug 24' under a step; '' for a done or skipped step."""
    if task['status'] == 'Completed' or task.get('skipped'):
        return ''
    start = ''
    if task['status'] != 'In Progress':  # a step waiting on an office has already started
        css, words = _start_text(task, by_id)
        start = f'<span class="start {css}">{esc(words)}</span><span class="sep">·</span>'
    return f'<div class="fly-when">{start}{_due_text(task, as_of)}</div>'


def _route_stop(data: dict, task: dict, api_url: str, boarding: dict | None) -> None:
    """A collapsed stop on the route, or the open one with everything needed to act on it."""
    tasks, by_id = data['workflow'], {item['id']: item for item in data['workflow']}
    skipped = bool(task.get('skipped')) and task['status'] != 'Completed'
    style = 'skipped' if skipped else STOP_STYLE.get(task['status'], 'ready')
    group = 'done' if task['status'] == 'Completed' else 'skipped' if skipped else 'ahead'
    marker = f'data-task="{esc(task["id"])}" data-group="{group}"'
    with st.container(key=f'fly_stop_{style}_{task["id"]}'):
        if skipped:
            text, action = st.columns([5, 1], vertical_alignment='center')
            with text:
                st.html(f'<div class="fly-stop" {marker}>'
                        f'{icon_img(task.get("category"), "fly-stop-icon")}'
                        f'<div><b>{esc(task_title(task))}</b><div class="meta">'
                        f'{_category_chip(task)}{_priority_chip(task)}'
                        f'<span class="hint">{esc(t("Skipped · not counted in your progress"))}</span>'
                        '</div></div></div>')
            with action:
                st.button(t('Add back'), key=f'fly_unskip:{task["id"]}', type='tertiary',
                          icon=':material/undo:', on_click=_skip,
                          args=(api_url, task['id'], False))
            return
        if task['id'] != selected_task_id(tasks):
            text, action = st.columns([5, 1], vertical_alignment='center')
            with text:
                st.html(f'<div class="fly-stop" {marker}>'
                        f'{icon_img(task.get("category"), "fly-stop-icon")}'
                        f'<div><b>{esc(task_title(task))}</b><div class="meta">'
                        f'{_category_chip(task)}{_priority_chip(task)}{_state_chip(task)}'
                        f'{_stop_extras(task)}</div>'
                        f'{_when_line(task, by_id, data["as_of"])}</div></div>')
            with action:
                st.button(t('Open'), key=f'fly_open:{task["id"]}', type='tertiary',
                          icon=':material/expand_more:', on_click=_select_task, args=(task['id'],))
            return
        # The open stop. Flip its title only when a completion just moved us here, never when
        # the student merely opened another stop.
        changing = bool(boarding) and boarding.get('next_id') == task['id']
        with st.container(key='flyover_gate'):
            st.html('<div class="fly-gate-top"><div class="fly-gate-text">'
                    + f'<div class="gate-step" {marker}>{esc(_step_label(task, tasks))}</div>'
                    + _board(task_title(task), changing)
                    + f'<div class="fly-gate-meta">{_category_chip(task)}{_priority_chip(task)}'
                    + f'{_state_chip(task)}{_stop_extras(task)}'
                    + f'{_status_mark(task, "flyover_status")}</div>'
                    + _when_line(task, by_id, data['as_of'])
                    + '</div>' + icon_img(task.get('category'), 'fly-gate-icon') + '</div>')
            with st.container(key='fly_gate_notes'):
                if note := due_note(task, data['as_of']):
                    getattr(st, note[0])(note[1] + _due_links(task))
                if task.get('next_action'):
                    st.info(task['next_action']['text'])
                for blocker in task.get('blockers') or []:
                    st.warning(blocker['explanation'])
                _registration_info(task)
                if task.get('prerequisites'):
                    st.button(t('What the steps before this one need'), key=f'fly_pre:{task["id"]}',
                              type='tertiary', icon=':material/description:',
                              help=t('Documents to bring and our sources'), on_click=_open_prereqs,
                              args=(task['id'],))
                if task['status'] == 'Blocked':
                    _resolve_section(task, api_url)

            # The checklist is where a step gets done, so it leads, in the primary colour;
            # Mark as done waits at the far end of the row.
            def gate_leading() -> None:
                st.button(t('View checklist'), key='flyover_checklist', on_click=go, type='primary',
                          args=('checklist', task['id']), icon=':material/checklist:')

            def gate_trailing() -> None:
                if task['priority'] != 'Required' and task['status'] != 'Completed':
                    reason = client.skip_blocker(data, task['id'])
                    st.button(t('Skip this step'), key='flyover_skip', type='tertiary',
                              icon=':material/do_not_disturb_on:', disabled=bool(reason),
                              help=t(reason) if reason else t(SKIP_HELP), on_click=_skip,
                              args=(api_url, task['id'], True))
                _calendar_button([task], 'fly_ics_task', t('Add to calendar'), f'{task["id"]}.ics')

            _status_control(data, task, api_url, 'flyover_status', leading=gate_leading,
                            trailing=gate_trailing, done_last=True)


def _route_header(data: dict, counted: list[dict], skipped: int, done: int) -> None:
    """The big "Your route" title, what the route is, and how far along it the student is."""
    st.html(f'<header class="fly-route-head"><div class="fly-eyebrow">'
            f'{esc(t("Today is {date}", date=day_heading(data["as_of"])))}</div>'
            f'<h1 class="fly-route-title">{esc(t("Your route"))}</h1>'
            f'<p class="fly-route-intro">{esc(t("Every step between landing and your first week of class, in order. A step that another one needs always comes before it."))}</p>'
            '</header>')
    with st.container(key='fly_route_meter', horizontal=True, vertical_alignment='bottom'):
        width = 100 * done / len(counted) if counted else 0
        meter_text = t('{done} of {total} steps complete · {ahead} still ahead', done=done,
                       total=len(counted), ahead=len(counted) - done)
        st.html(f'<div class="fly-meter" role="status"><div><b>{esc(meter_text)}</b>'
                + (f'<small>{esc(t("{count} skipped", count=skipped))}</small>' if skipped else '')
                + f'</div><div class="bar"><span style="width:{width:.0f}%"></span></div></div>')
        days = [d for item in counted if (d := _days_left(item, data['as_of'])) is not None]
        overdue, soon = sum(d < 0 for d in days), sum(0 <= d <= 7 for d in days)
        if overdue or soon:
            parts = ([f'<span class="fly-due over">{esc(t("{count} overdue", count=overdue))}</span>']
                     if overdue else []) + (
                [f'<span class="fly-due soon">{esc(t("{count} due in the next 7 days", count=soon))}</span>']
                if soon else [])
            st.html(f'<div class="fly-due-summary">{"".join(parts)}</div>')
        _calendar_button(counted, 'fly_ics_all', t('Add all dates to calendar'), 'flyover-dates.ics')


def _blocker(tasks: list[dict]) -> tuple[dict, int] | None:
    """The unfinished step that holds back the most "Not yet" steps, and how many it holds."""
    by_id = {task['id']: task for task in tasks}
    counts: dict[str, int] = {}
    for task in task_queue(tasks):
        if task['status'] != 'Blocked':
            continue
        for key in task.get('missing_prerequisites') or []:
            if key in by_id and by_id[key]['status'] != 'Completed':
                counts[key] = counts.get(key, 0) + 1
    if not counts:
        return None
    key = max(counts, key=lambda k: counts[k])  # first in route order wins a tie
    return by_id[key], counts[key]


def _blocked_note(tasks: list[dict]) -> None:
    """A warning over "Not yet": which step the locked ones are waiting for, and a way there."""
    found = _blocker(tasks)
    if not found:
        return
    task, count = found
    text = (t('The step below opens after “{title}”. Finish that one first.', title=task_title(task))
            if count == 1 else
            t('The {count} steps below open after “{title}”. Finish that one first.', count=count,
              title=task_title(task)))
    with st.container(key='fly_blocked_note', horizontal=True, vertical_alignment='center'):
        st.html(f'<div class="fly-blocked-note" role="note"><b>{esc(t("Blocked:"))}</b> '
                f'{esc(text)}</div>')
        st.button(t('Go to that step'), key='fly_blocker_go', type='tertiary',
                  icon=':material/arrow_upward:', on_click=_select_task, args=(task['id'],))


APPTS_MONTH = 'fly_appts_month'


def _appointments_card(data: dict) -> None:
    """Under the globe: the student's own appointments and due dates, a month at a time, what
    comes next, and anything that clashes. Open office times stay on each task's checklist."""
    tasks = data['workflow']
    by_id = {task['id']: task for task in tasks}
    offices = {office['office_id']: office['name'] for task in tasks
               for office in task.get('offices') or [] if office.get('office_id')}
    dated = route_dates(tasks, st.session_state.get('appointments', {}))
    as_of = date.fromisoformat(data['as_of'])
    _, months = SEMESTERS[_semester(data['student_profile'], data['as_of'])]
    if st.session_state.get(APPTS_MONTH) not in range(len(months)):
        here = (as_of.year, as_of.month)
        st.session_state[APPTS_MONTH] = months.index(here) if here in months else 0
    index = st.session_state[APPTS_MONTH]
    year, month = months[index]
    clashes = conflicts(dated, by_id, offices)
    with st.container(key='fly_appts'):
        st.html(f'<div class="fly-appts-head"><div class="fly-eyebrow">{esc(t("Calendar"))}</div>'
                f'<h2>{esc(t("Your appointments"))}</h2></div>'
                f'<p class="fly-appts-note">{esc(t("What you have booked and when things are due. To find open times, use View checklist."))}</p>')
        with st.container(key='fly_appts_nav', horizontal=True, vertical_alignment='center'):
            st.button(t('Previous month'), key='fly_appts_prev', icon=':material/chevron_left:',
                      type='tertiary', disabled=index == 0,
                      on_click=_cal_pick, args=(APPTS_MONTH, index - 1))
            st.html(f'<div class="fly-appts-month">{esc(month_year(month, year))}</div>')
            st.button(t('Next month'), key='fly_appts_next', icon=':material/chevron_right:',
                      type='tertiary', disabled=index == len(months) - 1,
                      on_click=_cal_pick, args=(APPTS_MONTH, index + 1))
        weeks = calendar.Calendar(firstweekday=6).monthdatescalendar(year, month)
        st.html(month_grid_html(year, month, dated, clashes, as_of, weeks)
                + f'<h3 class="fly-appts-h3">{esc(t("Coming up"))}</h3>'
                + agenda_html(dated, by_id, offices, clashes, as_of)
                + f'<h3 class="fly-appts-h3 clash">{esc(t("Conflicts · {count}", count=len(clashes)))}</h3>'
                + conflicts_html(clashes))


def _world_map(done: int, total: int, previous_done: int) -> None:
    """The bottom of the page: a gray world that a finished step builds one eighth of."""
    pieces = world_pieces(done, total)
    with st.container(key='fly_world'):
        st.html(f'<div class="fly-eyebrow">{esc(t("Your progress"))}</div>'
                f'<h2 class="fly-world-title">{esc(t("Your world, piece by piece"))}</h2>'
                f'<p class="fly-world-note">{esc(t("The world starts gray. Every step you finish pulls part of it together, shard by shard. {pieces} of 8 pieces built.", pieces=pieces))}</p>')
        st.html(world_map_html(pieces, world_pieces(previous_done, total),
                               bool(st.session_state.get('flyover_reduce_motion'))),
                unsafe_allow_javascript=True)


def _workflow(data: dict, api_url: str, boarding: dict | None = None) -> None:
    """Your route: the big title and the steps on the left, the globe and the student's
    appointments on the right, and the world map they build at the bottom."""
    tasks = data['workflow']
    counted = _counted(tasks)
    done = sum(task['status'] == 'Completed' for task in counted)
    previous_done = st.session_state.get('flyover_map_done', done)
    st.session_state['flyover_map_done'] = done
    with st.container(key='flyover_workflow'):
        # The API's answer is already in `data`; the feedback below only describes it.
        _status_feedback(data, boarding)
        left, right = st.columns([1.55, 1], gap='large')
        with right:
            st.html(globe_html(bool(st.session_state.get('flyover_reduce_motion'))),
                    unsafe_allow_javascript=True)
            if tasks:
                _appointments_card(data)
        with left:
            _route_header(data, counted, len(tasks) - len(counted), done)
            _route_list(data, api_url, boarding)
        if tasks:
            _world_map(done, len(counted), previous_done)
    by_id = {task['id']: task for task in tasks}
    if (opened := st.session_state.pop('flyover_prereq_open', None)) in by_id:
        _prereq_dialog(by_id[opened], by_id)


def _route_list(data: dict, api_url: str, boarding: dict | None) -> None:
    """The steps in their groups (or, in Calendar view, every date across them)."""
    tasks = data['workflow']
    if not tasks:
        st.info(t('No workflow steps are available. Generate a profile or try again.'))
        return
    # List (the route as it was) or Calendar (your own dates across every task).
    if st.session_state.get(ROUTE_VIEW) not in ROUTE_VIEWS:
        st.session_state[ROUTE_VIEW] = 'list'
    st.segmented_control(t('Show your route as'), list(ROUTE_VIEWS), key=ROUTE_VIEW,
                         format_func=lambda key: t(ROUTE_VIEWS[key]),
                         label_visibility='collapsed', selection_mode='single')
    if active_task(tasks) is None:
        st.success(t('Your checklist is complete. Confirm requirements with the relevant offices before your visit.'))
    if st.session_state.get(ROUTE_VIEW) == 'calendar':
        _route_calendar(data)
        return
    selected = selected_task_id(tasks)
    with st.container(key='fly_route'):
        for heading, note, items in _route_groups(tasks):
            if heading == 'Done':
                # History stays folded away, unless the open step is one of them.
                with st.expander(t('Done · {count}', count=len(items)), icon=':material/check_circle:',
                                 expanded=selected in {item['id'] for item in items}):
                    for task in items:
                        _route_stop(data, task, api_url, boarding)
                continue
            if heading == 'Not yet':
                _blocked_note(tasks)
            st.html(f'<div class="fly-route-label">{esc(t(heading))} '
                    f'<span class="count">{len(items)}</span></div>'
                    + (f'<p class="fly-route-note">{esc(t(note))}</p>' if note else ''))
            for task in items:
                _route_stop(data, task, api_url, boarding)


ROUTE_VIEW = 'fly_route_view'
ROUTE_VIEWS = {'list': '☰ List', 'calendar': '📆 Calendar'}
ROUTE_MARKS = {'appointment': '📅 {text}', 'due': '{text}', 'closed': '{text}'}
# A day's cell is tinted by what is on it (first match wins in style.css: appt, due, shut).
ROUTE_TINTS = {'appointment': 'appt', 'due': 'duex', 'closed': 'shut'}
ROUTE_LEGEND = (('appointment', '📅 Your appointment'), ('due', 'Due: a task deadline'),
                ('closed', 'Closed: an office you need'))


def _route_item_text(item: dict, by_id: dict) -> tuple[str, str, str, str | None]:
    """(kind label, title, detail, task id) for one dated item in the route calendar."""
    if item['kind'] == 'closed':
        # The holiday's name, without each source's own wording ("Labor Day: 'offices will…'").
        names = dict.fromkeys(re.split(r'[:(]', note)[0].strip() for note in item['notes'])
        return (t('Office closed'), ', '.join(name for name in names if name) or t('Closed'),
                t('Closed: {offices}', offices=', '.join(item['offices'])), None)
    task = by_id[item['task_id']]
    if item['kind'] == 'due':
        return t('Due'), task_title(task), t('Task deadline'), task['id']
    offices = {office['office_id']: office['name'] for office in task.get('offices') or []}
    at = clock(time.fromisoformat(item['time'])) if item.get('time') else t('Time not set')
    where = offices.get(item.get('office_id') or '')
    return (t('Appointment'), task_title(task), f'{at} · {where}' if where else at, task['id'])


def _route_calendar(data: dict) -> None:
    """Your dates across every task, a month at a time: appointments you recorded, task
    deadlines, and days an office your tasks use is closed. Opening hours stay on each
    task's own calendar, so office availability and your plans never look alike."""
    tasks = data['workflow']
    by_id = {task['id']: task for task in tasks}
    dated = route_dates(tasks, st.session_state.get('appointments', {}))
    as_of = date.fromisoformat(data['as_of'])
    label, months = SEMESTERS[_semester(data['student_profile'], data['as_of'])]
    month_key, day_key = 'fly_route_month', 'fly_route_day'
    if st.session_state.get(month_key) not in range(len(months)):
        here = (as_of.year, as_of.month)
        st.session_state[month_key] = months.index(here) if here in months else 0
    index = st.session_state[month_key]
    year, month = months[index]
    chosen = st.session_state.get(day_key)
    if not chosen or (date.fromisoformat(chosen).year, date.fromisoformat(chosen).month) != (year, month):
        chosen = (as_of if (as_of.year, as_of.month) == (year, month) else date(year, month, 1)).isoformat()
    grid_col, side_col = st.columns([3, 2], gap='large')
    with grid_col, st.container(key='fly_route_cal'):
        with st.container(key='fly_cal_nav'):
            back, title, ahead = st.columns([1, 4, 1], vertical_alignment='center')
            with back:
                st.button(t('Previous month'), key='fly_rc_prev', icon=':material/chevron_left:',
                          type='tertiary', disabled=index == 0,
                          on_click=_cal_pick, args=(month_key, index - 1))
            with title:
                st.html(f'<div class="fly-cal-title">{esc(month_year(month, year))} · '
                        f'{esc(t(label))}</div>')
            with ahead:
                st.button(t('Next month'), key='fly_rc_next', icon=':material/chevron_right:',
                          type='tertiary', disabled=index == len(months) - 1,
                          on_click=_cal_pick, args=(month_key, index + 1))
        with st.container(key='fly_rc_grid'):
            st.html('<div class="fly-cal-head">' + ''.join(
                f'<span>{esc(weekday(day, short=True))}</span>'
                for day in (date(2026, 8, 9) + timedelta(days=n) for n in range(7))) + '</div>')
            for week in calendar.Calendar(firstweekday=6).monthdatescalendar(year, month):
                for column, day in zip(st.columns(7, gap='xxsmall'), week, strict=True):
                    if day.month != month:
                        continue
                    items = dated.get(day.isoformat(), [])
                    marks = []
                    for item in items:
                        if item['kind'] == 'appointment':
                            text = short_clock(time.fromisoformat(item['time'])) if item.get('time') \
                                else t('Appointment')
                        else:
                            text = t('Due') if item['kind'] == 'due' else t('Closed')
                        marks.append(ROUTE_MARKS[item['kind']].format(text=text))
                    flags = ('sel' if day.isoformat() == chosen else 'day') + (
                        'today' if day == as_of else '') + ''.join(
                        sorted({ROUTE_TINTS[item['kind']] for item in items}))
                    with column, st.container(key=f'fly_rc_{flags}_{day:%Y%m%d}'):
                        st.button(f'{day.day}  \n' + '  \n'.join(marks or [' ']),
                                  key=f'fly_rc_pick:{day.isoformat()}', width='stretch',
                                  on_click=_cal_pick, args=(day_key, day.isoformat()))
        st.html('<div class="fly-cal-legend">' + ''.join(
            f'<span><i class="sw rc-{kind}"></i>{esc(t(text))}</span>' for kind, text in ROUTE_LEGEND)
            + '</div>')
    with side_col:
        picked = date.fromisoformat(chosen)
        with st.container(key='fly_rc_detail'):
            st.markdown('**' + day_heading(picked) + (' · ' + t('today') if picked == as_of else '')
                        + '**')
            items = dated.get(chosen, [])
            if not items:
                st.caption(t('Nothing on this day. Pick a day with a mark, or record an '
                             'appointment on a task’s checklist.'))
            for number, item in enumerate(items):
                kind, title, detail, task_id = _route_item_text(item, by_id)
                st.html(f'<div class="fly-rc-item"><div class="fly-eyebrow">{esc(kind)}</div>'
                        f'<b>{esc(title)}</b><div class="fly-rc-detail">{esc(detail)}</div></div>')
                if task_id:
                    st.button(t('Open task'), key=f'fly_rc_open:{number}:{task_id}',
                              icon=':material/arrow_forward:', type='primary',
                              on_click=go, args=('checklist', task_id))
        if not any(item['kind'] == 'appointment' for items in dated.values() for item in items):
            st.caption(t('Nothing booked yet. Pick an office day on a task’s checklist to book '
                         'it, and your appointment shows up here.'))
        st.html('<p class="fly-cl-note">' + esc(t(
            'This shows your own dates across every task. Each office’s opening hours stay '
            'on its task’s checklist.')) + '</p>')


def _open_route_calendar(task_id: str) -> None:
    """"See all your dates on your route": the route, in Calendar view, on the appointment."""
    appt = _appointment(task_id) or {}
    st.session_state[ROUTE_VIEW] = 'calendar'
    st.session_state['flyover_scroll'] = 'route_calendar'
    if appt.get('date'):
        st.session_state['fly_route_day'] = appt['date']
        st.session_state.pop('fly_route_month', None)
        data = st.session_state.get('flyover_data') or {}
        if data.get('as_of'):
            _, months = SEMESTERS[_semester(data.get('student_profile') or {}, data['as_of'])]
            day = date.fromisoformat(appt['date'])
            if (day.year, day.month) in months:
                st.session_state['fly_route_month'] = months.index((day.year, day.month))
    go('workflow')


def _start_booking(task_id: str, office_id: str, day: str) -> None:
    """"Book at …" opened the office's booking page in a new tab; get the appointment ready
    here (that office, that day) so coming back only needs the time."""
    for (store, key), value in booking_state(task_id, office_id, day).items():
        st.session_state.setdefault(store, {})[key] = value
    st.session_state[f'fly_appt_day:{task_id}'] = date.fromisoformat(day)
    st.session_state[f'fly_appt_time:{task_id}'] = None
    st.session_state['flyover_scroll'] = 'appointment'


def _office_hours(task: dict, as_of: str) -> None:
    """Compact office rows, shared by the "Before you go" preview and the Checklist tab.

    Hours only when confirmed for the workflow's date; otherwise show a dated reference.
    Each office name links directly to its source page.
    """
    offices = task.get('offices') or []
    if not offices:
        return
    st.markdown(t('#### Office hours'))
    for office in offices:
        with st.container():  # unkeyed: the preview and checklist may show the same task
            st.markdown(f'**{office["name"]}**' + _source_tags([office.get('source_url')]),
                        unsafe_allow_html=True)
            if office.get('address'):
                st.caption(office['address'])
            check = visit_hours(office, as_of)
            if check['confirmed']:
                st.write(hours_summary(office) + ' ' + t('(Pacific time)'))
                st.caption(office['period_note'])
                for closure in upcoming_closures(office, as_of):
                    st.caption(t('Listed closure · {closure}', closure=closure))
            elif check['reason'] == 'no_hours':
                st.markdown(t('**No hours published**'))
                st.caption(check['detail'] + ' ' + t('Check the official office page before visiting.'))
            else:
                st.markdown(f'**{t(HOURS_NOT_CONFIRMED)}** ({long_day(as_of)}).')
                st.caption(check['detail'] + ' ' + t('Check the official office page before visiting.'))
                # Kept as dated reference only: the source's own period words, its retrieval
                # date and verification state. No free-time match is worked out from these.
                with st.expander(t('Reference only: the hours this office published')):
                    st.caption(office['period_note'] + ' ' + t('Retrieved {date}.',
                                                               date=long_day(office['retrieved_on'])))
                    st.write(hours_summary(office) + ' ' + t('(Pacific time)'))
                    for closure in office.get('closures') or []:
                        st.caption(t('Listed closure · {closure}', closure=long_day(closure['date'])
                                     + ': ' + closure['note']))



def _task_action_links(task: dict) -> None:
    """Links to where the student acts, each labelled by its real destination."""
    for action in task_actions(task, source_label):
        st.link_button(action['label'], action['url'], type='primary', width='stretch')
        if action['note']:
            st.caption(action['note'])


def _visit_fact(task: dict, label: str, field: str, value: str, shown: str | None = None) -> None:
    """A visit fact as sourced, with its evidence one click away (never a repeated badge).
    `shown` is how to display it (a phone number as a call link); sources match `value`."""
    st.markdown(f'**{t(label)}:** {shown or value}' + _fact_tags(task, field, value),
                unsafe_allow_html=True)


def _registration_info(task: dict) -> None:
    window = task.get('registration_window')
    if not window:
        return
    term = t(ENROLLMENT_TERMS[window['term']])
    if window.get('needs') == 'published_period':
        text = t('{term} priority-group dates are not available in this guide yet.', term=term)
    elif window.get('needs') == 'enrollment_priority':
        text = t('Choose your enrollment priority in Profile setup to see your {term} '
                 'registration information.', term=term)
    else:
        start = medium_day(window['starts_on'])
        end = window.get('ends_on')
        dates = (t('{start} to {end}', start=start, end=medium_day(end))
                 if end and end != window['starts_on'] else start)
        label = t(ENROLLMENT_PRIORITIES[window['priority']])
        text = (t('{priority} · {term} registration begins {dates}.', priority=label, term=term,
                  dates=dates) if end is None else
                t('{priority} · {term} registration period: {dates}.', priority=label, term=term,
                  dates=dates))
    st.info(text + ' ' + t('Check your exact appointment date and time in '
                           '[eServices](https://ps.losrios.edu/). Enter the date you actually '
                           'register separately to calculate your payment deadline.'))
    if url := safe_url(window.get('source_url')):
        label = (t('Los Rios Fall 2026 priority dates · archived May 17, 2026')
                 if 'web.archive.org' in url else t('Official CRC priority registration dates'))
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
    st.markdown(t('#### Office calendar'))
    # An office that publishes no hours gets no calendar: it would only be guesses.
    offices = [office for office in listed if office.get('weekly_hours')]
    for office in listed:
        if not office.get('weekly_hours'):
            st.caption(t('{office} doesn’t publish its office hours, so there’s no calendar for '
                         'it. Call or email the office to book a time before you go.',
                         office=office['name']))
    if not offices:
        return
    if len(offices) > 1:
        query = st.text_input(t('Location'), key=f'fly_office_search:{task["id"]}',
                              placeholder=t('Search for a location here: office name, city or ZIP'),
                              icon=':material/search:')
        found = search_offices(offices, query)
        if not found:
            st.caption(t('No office matches that. Try a city like Sacramento or a ZIP code.'))
            found = offices
        elif query:
            st.caption(t('{count} of {total} offices match.', count=len(found), total=len(offices)))
        offices = found
    by_id = {office['office_id']: office for office in offices}
    pick_key = f'fly_cal_office:{task["id"]}'
    if st.session_state.get(pick_key) not in by_id:
        st.session_state.pop(pick_key, None)
    if len(offices) > 1:
        office_id = st.segmented_control(
            t('Office'), list(by_id), format_func=lambda key: by_id[key]['name'], key=pick_key,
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
            st.button(t('Previous month'), key='fly_cal_prev', icon=':material/chevron_left:',
                      type='tertiary', disabled=index == 0,
                      on_click=_cal_pick, args=(month_key, index - 1))
        with title:
            st.html(f'<div class="fly-cal-title">{esc(month_year(month, year))} · '
                    f'{esc(t(label))}</div>')
        with ahead:
            st.button(t('Next month'), key='fly_cal_next', icon=':material/chevron_right:',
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
            f'<span>{esc(weekday(day, short=True))}</span>'
            for day in (date(2026, 8, 9) + timedelta(days=n) for n in range(7)))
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
                    short = f'*{t(status["short"])}*' if status['short'] else ' '
                    st.button(f'{day.day}  \n{short}',
                              key=f'fly_cal_pick:{day.isoformat()}', width='stretch',
                              on_click=_cal_pick, args=(day_key, day.isoformat()))
    st.html('<div class="fly-cal-legend">' + ''.join(
        f'<span><i class="sw {kind}"></i>{esc(t(text))}</span>' for kind, text in CAL_LEGEND)
        + (f'<span>📅 {esc(t("Your appointment"))}</span>' if appt else '') + '</div>')

    picked = date.fromisoformat(chosen)
    status = day_status(office, picked)
    heading = day_heading(picked) + (' · ' + t('today') if picked == as_of else '')
    with st.container(key='fly_cal_detail'):
        st.markdown(f'**{heading}**')
        if picked.isoformat() == appt.get('date'):
            st.markdown('📅 ' + t('Your appointment: {when}', when=_appointment_text(task['id'])))
        st.markdown(esc(status['detail']) + _source_tags([status['source']]),
                    unsafe_allow_html=True)
        booking = booking_link(task, office)
        if booking and status['kind'] in ('open', 'unknown') and picked >= as_of:
            label = {'web': t('Book at {office}', office=office['name']),
                     'phone': t('Call {office} to book', office=office['name']),
                     'page': t('Open {office}’s page to book', office=office['name'])}[booking['kind']]
            st.link_button(label, booking['url'], type='primary', icon=':material/open_in_new:',
                           key=f'fly_book:{task["id"]}', on_click=_start_booking,
                           args=(task['id'], office['office_id'], picked.isoformat()))
            st.caption(t('Booking happens with the office, not in Flyover. This day and office '
                         'are filled in below, so when you’re back you only add the time.'))


STEP_GROUPS = (('prepare', 'Prepare', ':material/inventory_2:'),
               ('book', 'Book', ':material/event:'), ('do', 'Go and do it', ':material/check_circle:'))


def _fact_rule_ids(task: dict, field: str, text: str) -> list[str]:
    guide = task.get('before_you_go') or {}
    return [c['rule_id'] for c in guide.get('citations') or []
            if c.get('field') == field and c.get('text') == text]


def _step_urls(task: dict, rule_id: str) -> list[str]:
    return list(dict.fromkeys(url for source in task.get('sources') or []
                              if source.get('rule_id') == rule_id
                              and (url := safe_url(source.get('url')))))


def _tick(label: str, urls: list[str], key: str) -> bool:
    """A checkbox with its Source chips beside it, outside the label: a link inside a
    checkbox label only ticks the box, so the chip has to be its own element to open."""
    if not urls:
        return st.checkbox(label, key=key)
    with st.container(horizontal=True, vertical_alignment='center', gap='small'):
        ticked = st.checkbox(label, key=key)
        st.html(f'<span class="fly-tick-src">{_source_tags(urls)}</span>', width='content')
    return ticked


def _step_state(task_id: str) -> dict:
    """{step id: ticked?} for one task, kept for this session (like documents on hand)."""
    return st.session_state.setdefault('steps_done', {}).setdefault(task_id, {})


def _task_step_list(task: dict) -> list[dict]:
    """The steps the student ticks: the task's guide when it has one (T1: in doing order,
    with documents explained), else its rules.json steps. One list, one progress state."""
    # None/[] = no guide for this task or this student's school: the rules.json steps.
    if guide := (task.get('guide') or {}).get('steps'):
        # id from the title, so a tick stays with its step if school scoping drops another;
        # text is what step_text falls back to (the guide has no translations yet).
        return [{**step, 'id': 'guide-' + re.sub(r'[^a-z0-9]+', '-', step['title'].lower()).strip('-'),
                 'kind': None, 'text': step['title']} for step in guide]
    return task.get('steps') or []


def _step_items(task: dict) -> list[tuple[str, str, str, list[str]]]:
    """(key, kind, label, source urls) for every tickable item: the task's steps, and its documents as
    Prepare items, so "what to bring" lives in the same list."""
    guide = task.get('before_you_go') or {}
    # A document a step already covers (same source) is not listed twice.
    step_rules = {step['rule_id'] for step in _task_step_list(task)}
    items = [(f'flyover_doc:{task["id"]}:{doc}', 'prepare',
              doc if doc.lower().startswith('bring') else t('Bring: {item}', item=doc),
              _fact_urls(task, 'required_documents', doc))
             for doc in dict.fromkeys(guide.get('required_documents') or [])
             if not set(_fact_rule_ids(task, 'required_documents', doc)) <= step_rules]
    items += [(f'flyover_step:{task["id"]}:{step["id"]}', step['kind'],
               step_text(task['id'], step), _step_urls(task, step['rule_id']))
              for step in _task_step_list(task)]
    return items


def step_progress(task: dict) -> tuple[int, int]:
    """(ticked, total) small steps for a task in this session."""
    done = _step_state(task['id'])
    docs = st.session_state.get('documents_on_hand', {}).get(task['id'], {})
    items = _step_items(task)
    ticked = sum(bool(docs.get(key.split(':', 2)[2]) if key.startswith('flyover_doc:')
                      else done.get(key.rsplit(':', 1)[1])) for key, *_ in items)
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
        st.session_state.get('fly_booking', {}).pop(task_id, None)
    else:
        office = (appointments.get(task_id) or {}).get('office_id')
        appointments[task_id] = {'date': day.isoformat(),
                                 'time': at.strftime('%H:%M') if at else None}
        if office:
            appointments[task_id]['office_id'] = office
        if at:
            st.session_state.get('fly_booking', {}).pop(task_id, None)


def _clear_appointment(task_id: str) -> None:
    st.session_state.setdefault('appointments', {}).pop(task_id, None)
    st.session_state.get('fly_booking', {}).pop(task_id, None)
    for key in (f'fly_appt_day:{task_id}', f'fly_appt_time:{task_id}'):
        st.session_state.pop(key, None)


def _calendar_button(tasks: list[dict], key: str, label: str, file_name: str) -> None:
    """A .ics download of these tasks' deadlines and recorded appointments; nothing if none.

    Built here from what the page shows and never sent anywhere (flyover_calendar).
    """
    ics = calendar_file(tasks, st.session_state.get('appointments', {}))
    if ics:
        st.download_button(label, data=ics, file_name=file_name, mime='text/calendar',
                           key=key, icon=':material/calendar_add_on:', type='tertiary',
                           on_click='ignore',
                           help=t('Downloads a calendar file (.ics) with a reminder the day '
                                'before. Open it to add the dates to your phone or computer '
                                'calendar. Nothing is sent anywhere.'))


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
        offices = {office['office_id']: office['name'] for office in task.get('offices') or []}
        if appt.get('office_id') in offices:
            st.markdown(t('**Office:** {office}', office=offices[appt['office_id']]))
        if st.session_state.get('fly_booking', {}).get(task_id):
            st.info(t('Booked it? Check the date and add the time. Change the date if the '
                      'office gave you a different day.'), icon=':material/event_available:')
        day_col, time_col = st.columns(2)
        with day_col:
            st.date_input(t('My appointment date'), key=day_key, on_change=_keep_appointment,
                          args=(task_id,), help=t('Only for your own planning. Nothing is booked.'))
        with time_col:
            st.time_input(t('Time (optional)'), key=time_key, step=900, on_change=_keep_appointment,
                          args=(task_id,))
        if appt.get('date'):
            day = date.fromisoformat(appt['date'])
            at = time.fromisoformat(appt['time']) if appt.get('time') else None
            for office in task.get('offices') or []:
                if not office.get('weekly_hours'):
                    continue  # publishes no hours: nothing to check against
                if found := appointment_check(office, day, at):
                    getattr(st, found[0])(found[1])
            with st.container(horizontal=True, vertical_alignment='center'):
                _calendar_button([{**task, 'due': None}], f'fly_appt_ics:{task_id}',
                                 'Add this appointment to calendar', f'{task_id}-appointment.ics')
                st.button(t('Clear appointment'), key=f'fly_appt_clear:{task_id}', type='tertiary',
                          icon=':material/close:', on_click=_clear_appointment, args=(task_id,))
                st.button(t('See all your dates on your route'), key=f'fly_appt_route:{task_id}',
                          type='tertiary', icon=':material/arrow_forward:',
                          on_click=_open_route_calendar, args=(task_id,))


KIND_ORDER = {kind: index for index, (kind, _, _) in enumerate(STEP_GROUPS)}


def _ordered_steps(task: dict) -> list[dict]:
    """The task's steps in doing order: Prepare, then Book, then Go and do it. A guide is
    already in doing order and has no kinds, so the stable sort keeps it as written."""
    return sorted(_task_step_list(task), key=lambda step: KIND_ORDER.get(step['kind'], 9))


def _finish_step(task_id: str, step_id: str) -> None:
    """"Done · next step": tick the current step, which shows the next one."""
    st.session_state[f'flyover_step:{task_id}:{step_id}'] = True
    _step_state(task_id)[step_id] = True


def _step_heading(task: dict) -> str:
    """For task N · Steps, with the low-poly control tower beside it."""
    steps = _task_step_list(task)
    done = _step_state(task['id'])
    for step in steps:
        key = f'flyover_step:{task["id"]}:{step["id"]}'
        if key in st.session_state:
            done[step['id']] = bool(st.session_state[key])
    finished = sum(1 for step in steps if done.get(step['id']))
    number, _ = task_number(st.session_state['flyover_data']['workflow'], task['id'])
    progress = (t('{done} of {total} steps done for this task', done=finished, total=len(steps))
                if steps else '')
    width = round(100 * finished / len(steps)) if steps else 0
    return (f'<div class="fly-section-head"><div><div class="fly-eyebrow">'
            f'{esc(t("For task {n}", n=number))}</div><h3 class="fly-cl-heading">{esc(t("Steps"))}</h3>'
            f'</div><span class="fly-section-progress">{esc(progress)}</span>'
            + lowpoly_img('lowpoly-tower.webp', 'fly-art-tower') + '</div>'
            f'<div class="fly-progress" aria-hidden="true"><i style="width:{width}%"></i></div>')


def _task_steps(data: dict, task: dict, api_url: str) -> None:
    """The task's steps, one at a time: each finished step stays (ticked), the next one
    appears below it. Documents to bring are in Before you go beside the steps."""
    items = _step_items(task)
    if not items:
        st.caption(t('No step-by-step guidance on file yet. Check the official page below.'))
        return
    labels = {key: (label, urls) for key, _, label, urls in items}
    steps = _ordered_steps(task)
    ids = [step['id'] for step in steps]
    done = _step_state(task['id'])
    for step_id in ids:  # a box ticked this run counts now, so the next step shows at once
        if (key := f'flyover_step:{task["id"]}:{step_id}') in st.session_state:
            done[step_id] = bool(st.session_state[key])
    shown = revealed_steps(ids, done)
    current = next((index for index, step_id in enumerate(ids) if not done.get(step_id)), None)
    with st.container(key='fly_cl_steps'):
        if task.get('guide') and lang() != 'en':
            # The guide text is written in English only; say so instead of mixing silently.
            st.caption(t('These steps are in English for now.'))
        for number, step in enumerate(steps[:shown], start=1):
            key = f'flyover_step:{task["id"]}:{step["id"]}'
            state = 'done' if done.get(step['id']) else ('now' if number - 1 == current else 'open')
            with st.container(key=f'fly_step_{state}_{number}'):
                kind = next((heading for k, heading, _ in STEP_GROUPS if k == step['kind']), '')
                # A guide step heads its card with its own title (English only for now);
                # a rules.json step has no title, so it shows its kind (Prepare, Book, ...).
                title = step.get('title') if lang() == 'en' else None
                st.html(f'<div class="fly-step-top"><span class="fly-step-num">'
                        f'{"✓" if state == "done" else number}</span>'
                        f'<span class="fly-step-title">{esc(title or t(kind))}</span></div>')
                if key not in st.session_state:
                    st.session_state[key] = done.get(step['id'], False)
                done[step['id']] = _tick(*labels[key], key)
                if 'instructions' in step and state != 'done':
                    _guide_detail(task, step)  # a ticked card stays short
        if current is not None:
            last = current == len(ids) - 1
            st.button(t('Finish this task ({n}/{total})', n=current + 1, total=len(ids)) if last
                      else t('Done · next step ({n}/{total})', n=current + 1, total=len(ids)),
                      key='fly_step_next', type='primary', icon=':material/arrow_forward:',
                      on_click=_finish_step, args=(task['id'], ids[current]))
        ticked, total = step_progress(task)
        st.caption(t('{ticked} of {total} steps ticked · your own list for this session, not '
                     'an eligibility decision.', ticked=ticked, total=total))
        if ticked == total and task['status'] in ('Ready', 'In Progress'):
            st.success(t('Everything here is ticked. Is this step done?'))
            st.button(t('Mark as done'), key='fly_steps_done', type='primary',
                      icon=':material/check:', on_click=_set_status,
                      args=(api_url, task['id'], 'Completed'))
        elif task['status'] == 'Completed':
            tasks = data['workflow']
            order = [item['id'] for _, _, group in _route_groups(tasks) for item in group]
            following = next_unfinished(order, {item['id']: item for item in tasks}, task['id'])
            number, _ = task_number(tasks, task['id'])
            if following:
                st.button(t('Task {n} complete · go to the next task', n=number),
                          key='fly_cl_next_open', type='primary', icon=':material/arrow_forward:',
                          on_click=_switch_checklist, args=(following,))


def _guide_detail(task: dict, step: dict) -> None:
    """A guide step's detail inside its card (T1): what to do, whether its source is
    verified and when it was checked, its document explained, and what comes next."""
    # Verified only when the task's own source for this rule is (URL, verification date
    # and status), the same check as the rest of the page; last_checked is shown beside it.
    verified = any(source_verified(source) for source in task.get('sources') or []
                   if source.get('rule_id') == step['rule_id'])
    tag = '' if verified else f' <span class="fly-tag">{esc(t("Not verified"))}</span>'
    # None = the rule has no check date on file, so no date is shown (never invented).
    checked = (f' <small class="fly-guide-date">{esc(t("Last checked {date}", date=day))}</small>'
               if (day := step.get('last_checked')) else '')
    st.html(f'<div class="fly-guide-step"><p>{esc(step["instructions"])}{tag}{checked}</p></div>')
    if doc := step.get('document'):
        with st.expander(t('What is this document?'), icon=':material/description:'):
            st.html(f'<p><strong>{esc(doc["name"])}</strong>: {esc(doc["meaning"])}</p>'
                    f'<p><strong>{esc(t("Where to get it:"))}</strong> '
                    f'{esc(doc["where_to_get"])}</p>')
    st.html(f'<p class="fly-guide-next"><strong>{esc(t("Next step:"))}</strong> '
            f'{esc(step["next_step"])}</p>')


def _bag_items(task: dict) -> list[tuple[str, str, list[str]]]:
    """(key, label, source urls) for every document to bring. Unlike the steps list, a document a step
    also mentions is listed here too: the steps say what to do, this is what to pack."""
    docs = dict.fromkeys((task.get('before_you_go') or {}).get('required_documents') or [])
    return [(f'flyover_doc:{task["id"]}:{doc}',
             doc if doc.lower().startswith('bring') else t('Bring: {item}', item=doc),
             _fact_urls(task, 'required_documents', doc)) for doc in docs]


def _before_you_go(task: dict) -> None:
    """The documents to bring, ticked off as the student packs them (kept for this session)."""
    docs = _bag_items(task)
    store = st.session_state.setdefault('documents_on_hand', {}).setdefault(task['id'], {})
    with st.container(key='fly_cl_bag'):
        st.markdown(t('#### Before you go'))
        if not docs:
            st.caption(t('No documents are listed for this task.'))
            return
        for key, label, urls in docs:
            name = key.split(':', 2)[2]
            if key not in st.session_state:
                st.session_state[key] = store.get(name, False)
            store[name] = _tick(label, urls, key)
        packed = sum(1 for key, *_ in docs if store.get(key.split(':', 2)[2]))
        st.caption(t('{packed} of {total} packed', packed=packed, total=len(docs)))


def _checklist(data: dict, task: dict, api_url: str) -> None:
    """One task below its header, in the order a student uses it: the steps with Before you
    go beside them, then contacting the office and scheduling the visit. Every fact appears
    once, with its source beside it."""
    guide = task.get('before_you_go') or {}

    with st.container(key='fly_cl_todo'):
        st.html(_step_heading(task))
        if note := due_note(task, data['as_of']):
            getattr(st, note[0])(note[1] + _due_links(task))
        for blocker in task.get('blockers') or []:
            st.warning(blocker['explanation'])
        _registration_info(task)
        _resolve_section(task, api_url)
        with st.container(key='fly_cl_body'):
            steps_col, bag_col = st.columns([3, 1], gap='large')
            with steps_col:
                _task_steps(data, task, api_url)
            with bag_col:
                if _bag_items(task):
                    _before_you_go(task)
                st.html('<dl class="fly-cl-details">'
                        f'<dt>{esc(t("Priority"))}</dt><dd>{_priority_chip(task)}</dd>'
                        f'<dt>{esc(t("Category"))}</dt><dd>{_category_chip(task)}</dd></dl>')
        # Tips that aren't already a step (a step's own source needs no second line).
        step_rules = {step['rule_id'] for step in _task_step_list(task)}
        tips = [tip for tip in dict.fromkeys(guide.get('warnings') or [])
                if not set(_fact_rule_ids(task, 'warnings', tip)) <= step_rules]
        if tips:
            with st.expander(t('Good to know · {count}', count=len(tips)), icon=':material/lightbulb:'):
                st.markdown('\n'.join(f'- {tip}{_fact_links(task, "warnings", tip)}'
                                       for tip in tips))

    books = any(step['kind'] == 'book' for step in task.get('steps') or [])
    if books or task.get('offices'):
        with st.container(key='fly_cl_contact'):
            title = t('Schedule your appointment') if books else t('Contact the office')
            st.html(f'<div class="fly-section-head"><h3 class="fly-cl-heading">{esc(title)}</h3>'
                    '<div class="fly-art-sky">'
                    + lowpoly_img('lowpoly-cloud-small.webp', 'fly-art-cloud-s')
                    + lowpoly_img('lowpoly-plane.webp', 'fly-art-plane')
                    + lowpoly_img('lowpoly-cloud-large.webp', 'fly-art-cloud-l') + '</div></div>')
            _office_calendar(task, data)
            if books:
                st.markdown(t('#### Your appointment'))
                _appointment_section(data, task)

    with st.expander(t('Contact the office'), icon=':material/contact_support:'):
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
            st.link_button(action['label'], action['url'], type='secondary')
            if action['note']:
                st.caption(action['note'])
        st.button(t('Talk to the office (phone, visit or email)'), key='fly_cl_handoff',
                  icon=':material/record_voice_over:', on_click=go, args=('handoff', task['id']),
                  help=t('Write your question in any language; get English to say or send.'))
        if missing:
            # One quiet line for everything not on file.
            st.caption(t('Not listed yet: {items}. Ask the office.',
                         items=', '.join(t(item) for item in missing)))

    if task['status'] != 'Completed' and (st.session_state.get('flyover_account') or {}).get('email'):
        with st.expander(t('Email me a reminder'), icon=':material/notifications:'):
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
    st.markdown(t('#### Email me a reminder'))
    today = datetime.now(PACIFIC).date()
    with st.form(f'fly_reminder_form:{task["id"]}', border=False):
        day_col, time_col = st.columns(2)
        with day_col:
            day = st.date_input(t('Day'), value=today + timedelta(days=1), min_value=today,
                                max_value=today + timedelta(days=30),
                                key=f'fly_rem_day:{task["id"]}')
        with time_col:
            at = st.time_input(t('Time (Pacific)'), value=time(9, 0), step=900,
                               key=f'fly_rem_time:{task["id"]}')
        consent = st.checkbox(f'Email this reminder to {masked(email)}',
                              key=f'fly_rem_ok:{task["id"]}')
        submitted = st.form_submit_button(t('Schedule reminder'))
    st.caption(t("A nudge to act on this step. It doesn't book anything, and the demo only emails "
               'addresses the team allowed. Reminders use today’s real date and time, not the '
               'demo’s date.'))
    if submitted:
        if not consent:
            st.error(t('Tick the box to agree to the email first.'))
        elif day is None or at is None:
            st.error(t('Choose a day and a time.'))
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
            st.button(t('Cancel'), key=f'fly_rem_cancel:{reminder["reminder_id"]}', type='tertiary',
                      on_click=_cancel_one, args=(api_url, reminder['reminder_id']))
        st.button(t('Check status'), key=f'fly_rem_status:{reminder["reminder_id"]}',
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
        st.button(t('Resolve blocker'), key='flyover_resolve:' + task['id'] + where, on_click=_resolve,
                  args=(api_url, task['id']), icon=':material/mail:',
                  help=t('Marks the missing step as waiting on an office and drafts an email to send.'))
    if st.session_state.get('flyover_resolve_error') == task['id']:
        st.error(t('Could not resolve this blocker. Your progress has been kept. Try again.'))
    email = st.session_state.get('flyover_email') or {}
    if email.get('task_id') != task['id']:
        return
    if draft := email.get('draft'):
        st.warning(t('Draft email. Fill in the placeholders, review it, and send it '
                   'yourself. Nothing has been sent.'))
        st.code(f'Subject: {draft["subject"]}\n\n{draft["body"]}', language=None, wrap_lines=True)
    else:
        st.info(t('The missing step is now waiting on an office. No email draft is available.'))


def _pill(status: str) -> str:
    css, symbol = PILLS.get(status, ('neutral', '?'))
    label = STATUS_LABELS.get(status, status or 'Unknown')
    return f'<span class="fly-pill {css}">{symbol} {esc(label)}</span>'


def _priority_chip(task: dict) -> str:
    """Only Required steps stand out ("Must do"); the others are a quiet word."""
    if task.get('priority') == 'Required':
        return f'<span class="gate-priority must">{esc(t("Must do"))}</span>'
    return f'<span class="fly-soft">{esc(t(task.get("priority") or ""))}</span>'


def _category_chip(task: dict) -> str:
    """School, Immigration, DMV, Bank or SSN & work; '' = no category. No emoji: on the route
    the place's 3D icon sits beside the step (flyover_route.icon_img)."""
    category = task.get('category') or ''
    if category not in CATEGORIES:
        return ''
    _, label = CATEGORIES[category]
    return f'<span class="fly-cat {category}">{esc(t(label))}</span>'


def _state_chip(task: dict) -> str:
    """A label only when the status says something: waiting on an office, or done."""
    if task['status'] == 'Completed':
        return f'<span class="fly-state done">✓ {esc(t("Done"))}</span>'
    if task['status'] != 'In Progress' or task.get('skipped'):
        return ''
    since = (st.session_state.get(WAITING_KEY) or {}).get(task['id'])
    if since:
        day = date.fromisoformat(since)
        text = t('Waiting since {date}', date=short_day(day))
        return f'<span class="fly-state waiting">⏳ {esc(text)}</span>'
    return f'<span class="fly-state waiting">⏳ {esc(t("Waiting on office"))}</span>'


def _status_mark(task: dict, widget: str) -> str:
    """The status in words for screen readers (the labels and buttons show it to everyone)."""
    status = task['status']
    return (f'<span class="fly-sr" data-widget="{esc(widget)}" data-status="{esc(status)}">'
            f'{esc(t("Status: {status}", status=t(STATUS_LABELS.get(status, status))))}</span>')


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
        text = t('Overdue · was due {date}', date=short_day(due_on))
        return f'<span class="fly-due over">{esc(text)}</span>'
    text = (t('Due today') if days == 0 else t('Due tomorrow') if days == 1
            else t('Due in {days} days', days=days) if days <= 7
            else t('Due {date}', date=short_day(due_on)))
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
        f'aria-label="{esc(t("Source"))}: {esc(source_label(url))}">{esc(t("Source"))} ↗</a>'
        for url in links)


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
    return ''.join(f' [{t("Source")} ↗]({url})' for source in task.get('sources') or []
                   if source.get('rule_id') == rule_id and (url := safe_url(source.get('url'))))


def _fact_tags(task: dict, field: str, text: str) -> str:
    return _source_tags(_fact_urls(task, field, text))


def _fact_links(task: dict, field: str, text: str) -> str:
    # Checkbox and alert labels support Markdown links, rather than raw HTML.
    return ''.join(f' [{t("Source")} ↗]({url})' for url in _fact_urls(task, field, text))


def _source_rows(sources: list[dict]) -> str:
    """An answer's sources: one link per page, then "Not verified" unless every source
    cited from that page is, and the oldest date one was last checked (T2)."""
    pages: dict[str, list[dict]] = {}
    for source in sources:
        if link := safe_url(source.get('url')):
            pages.setdefault(link, []).append(source)
    rows = []
    for link, cited in pages.items():
        tag = ('' if all(source_verified(source) for source in cited)
               else f' <span class="fly-tag">{esc(t("Not verified"))}</span>')
        # The oldest date, so a page is never shown as fresher than its oldest part.
        days = [source['last_verified'] for source in cited if source.get('last_verified')]
        checked = (f' <small class="fly-guide-date">'
                   f'{esc(t("Last checked {date}", date=min(days)))}</small>' if days else '')
        rows.append(f'<div>{_source_tags([link])}{tag}{checked}</div>')
    return ''.join(rows)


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
  }} else if (target === 'appointment' || target === 'route_calendar') {{
    const el = doc.querySelector(target === 'appointment' ? '.st-key-fly_appt_box' : '.st-key-fly_route_cal');
    if (el) top = main.scrollTop + el.getBoundingClientRect().top - 120;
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


# The status bars in the task header: one per task, by status (View Checklist redesign).
BAR_KINDS = {'Completed': 'done', 'In Progress': 'wait', 'Ready': 'todo', 'Blocked': 'lock'}
BAR_LEGEND = (('done', 'Done'), ('wait', 'Waiting on office'), ('todo', 'To do'),
              ('lock', 'Locked: another step comes first'), ('skip', 'Skipped'))


def _pick_from_dropdown(key: str) -> None:
    _switch_checklist(st.session_state[key])


def _task_header(data: dict, task: dict, api_url: str) -> None:
    """Task N of M, a bar per task (status at a glance, click to open), the task picker, and
    a note that the steps below finish this one task, not the whole checklist."""
    tasks = data['workflow']
    by_id = {item['id']: item for item in tasks}
    number, total = task_number(tasks, task['id'])
    done = sum(1 for item in tasks if item['status'] == 'Completed')
    with st.container(key='fly_cl_task'):
        head, side = st.columns([3, 2], vertical_alignment='bottom')
        with head:
            st.html(f'<div class="fly-eyebrow">{esc(t("Your checklist"))}</div>'
                    f'<h2 class="fly-cl-heading">{esc(t("Task {n} of {total}", n=number, total=total))}</h2>')
        with side, st.container(key='fly_cl_bars', horizontal=True, horizontal_alignment='right',
                                vertical_alignment='center', gap='xxsmall'):
            with st.popover(t('What do these bars mean?'), icon=':material/info:', type='tertiary',
                            key='fly_cl_bars_info'):
                st.markdown(t('**Your whole checklist at a glance.** Each bar is one task, '
                              'colored by its status. The outlined bar is the task you’re on. '
                              'Click a bar to open that task.'))
                st.html('<div class="fly-bar-legend">' + ''.join(
                    f'<span><i class="fly-bar-sw {kind}"></i>{esc(t(text))}</span>'
                    for kind, text in BAR_LEGEND) + '</div>')
            for index, item in enumerate(tasks, start=1):
                kind = 'skip' if item.get('skipped') and item['status'] != 'Completed' else \
                    BAR_KINDS.get(item['status'], 'todo')
                current = '_cur' if item['id'] == task['id'] else ''
                label = t('Task {n}: {title} ({status})', n=index, title=task_title(item),
                          status=t(STATUS_LABELS.get(item['status'], item['status'])))
                st.button(label, key=f'fly_bar_{kind}{current}_{index}', help=label,
                          on_click=_switch_checklist, args=(item['id'],))
            st.caption(t('{done} of {total} done', done=done, total=total))
        order = [item['id'] for item in tasks]
        # One widget per language: its options are drawn in that language's words.
        pick = f'fly_cl_pick:{lang()}'
        st.session_state[pick] = task['id']
        with st.container(key='fly_cl_selection'):
            picker, status = st.columns([3, 2], vertical_alignment='top', gap='large')
            with picker:
                st.selectbox(t('Task'), order, key=pick, on_change=_pick_from_dropdown, args=(pick,),
                             format_func={key: f'{n}. {task_title(by_id[key])}'
                                          for n, key in enumerate(order, start=1)}.get,
                             label_visibility='collapsed')
                st.html(f'<div class="fly-card-meta">{_state_chip(task)}{_priority_chip(task)}'
                        f'{_stop_extras(task)}</div>' + _when_line(task, by_id, data['as_of']))
            with status:
                st.html(_status_mark(task, 'flyover_checklist_status')
                        + f'<span class="fly-cl-status">'
                        f'{esc(t(STATUS_LABELS.get(task["status"], task["status"])))}</span>')
                if task['status'] != 'Blocked':
                    _status_control(data, task, api_url, 'flyover_checklist_status',
                                    trailing=lambda: _calendar_button([task], 'fly_ics_checklist',
                                                                      t('Add to calendar'),
                                                                      f'{task["id"]}.ics'))
                else:
                    _calendar_button([task], 'fly_ics_checklist', t('Add to calendar'),
                                     f'{task["id"]}.ics')
        others = other_open_tasks(tasks, task['id'])
        st.html('<p class="fly-cl-note">' + esc(
            t('The steps below finish this one task. When they’re done, you’ll still have '
              '{count} other tasks on your checklist.', count=others) if others else
            t('The steps below finish this one task. It’s the last one left on your checklist.'))
            + '</p>')


def _checklist_page(data: dict, api_url: str) -> None:
    """One task's page (View Checklist redesign): back to the route, the task header with a
    bar per task and a picker, the task's steps and appointment, the clouds, then Previous /
    Next task in the route's own order."""
    tasks = data['workflow']
    if not tasks:
        st.info(t('No workflow steps are available yet.'))
        return
    by_id = {task['id']: task for task in tasks}
    order = [task['id'] for _, _, items in _route_groups(tasks) for task in items]
    task_id = selected_task_id(tasks)
    st.session_state[ROUTE_VIEW] = 'list'  # the route opens on List unless a link asks for Calendar
    with st.container(key='fly_checklist'):
        index = order.index(task_id)
        number, total = task_number(tasks, task_id)
        with st.container(key='fly_cl_breadcrumb', horizontal=True, vertical_alignment='center'):
            st.button(t('Back to your route'), key='fly_cl_back', icon=':material/west:',
                      type='tertiary', on_click=go, args=('workflow',))
            st.html(f'<nav aria-label="Breadcrumb" class="fly-cl-crumb">'
                    f'<span>›</span> {esc(t("Checklist"))} <span>›</span> '
                    f'<strong>{esc(task_title(by_id[task_id]))}</strong></nav>')
            st.html(f'<span class="fly-cl-position">{number} / {total}</span>')
            st.button(t('Previous task'), key='fly_cl_crumb_prev', icon=':material/chevron_left:',
                      disabled=index == 0, on_click=_switch_checklist,
                      args=(order[max(0, index - 1)],))
            st.button(t('Next task'), key='fly_cl_crumb_next', icon=':material/chevron_right:',
                      disabled=index == len(order) - 1, on_click=_switch_checklist,
                      args=(order[min(len(order) - 1, index + 1)],))
        _task_header(data, by_id[task_id], api_url)
        _checklist(data, by_id[task_id], api_url)
    with st.container(key='fly_cl_clouds'):
        components.html(clouds_html(bool(st.session_state.get('flyover_reduce_motion'))),
                        height=200)
    with st.container(key='fly_checklist_end'):
        index = order.index(task_id) if task_id in order else 0
        with st.container(key='fly_cl_pager'):
            before, after = st.columns(2)
            if index > 0:
                with before:
                    st.button(t('Previous task'), key='fly_cl_prev', icon=':material/arrow_back:',
                              on_click=_switch_checklist, args=(order[index - 1],))
                    st.caption(task_title(by_id[order[index - 1]]))
            if index < len(order) - 1:
                with after:
                    st.button(t('Next task'), key='fly_cl_next', icon=':material/arrow_forward:',
                              type='primary', on_click=_switch_checklist, args=(order[index + 1],))
                    st.caption(task_title(by_id[order[index + 1]]))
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
    st.button(t('Back to Workflow and readiness'), key='flyover_profile_back', on_click=go,
              args=('workflow',),
              icon=':material/west:', type='tertiary')
    with st.container(key='fly_profile_page'):
        st.subheader(t('Your profile'))
        account = st.session_state.get('flyover_account')
        st.caption(t('Signed in as {email}', email=masked(account['email'])) if account
                   else t('Demo visitor · a sample student, no account'))
        arrival = date.fromisoformat(profile['arrival_date'])
        days = (date.fromisoformat(data['as_of']) - arrival).days
        since = t('{days} days ago', days=days) if days >= 0 else t('in {days} days', days=-days)
        # "3 days ago" is counted from the workflow's date, so that date is shown too.
        facts = [('Walkthrough date', long_day(data['as_of'])),
                 ('School', profile['institution']), ('Visa type', profile['visa_type']),
                 ('Arrival date', f'{long_day(arrival)} · {since}'),
                 ('Program start date', long_day(profile['program_start_date'])
                  if profile.get('program_start_date') else t('Not given')),
                 ('Student type', t(STUDENT_TYPES.get(profile.get('student_type'), 'Not given'))),
                 ('Has an SSN', t('Yes') if profile['has_ssn'] else t('No')),
                 ('On-campus job', t({True: 'Yes', False: 'No'}.get(profile.get('has_campus_job'),
                                                                    'Not given'))),
                 ('From the DMV', t(DMV_GOALS.get(profile.get('dmv_goal')) or '')),
                 ('Enrollment term', t(ENROLLMENT_TERMS.get(profile.get('enrollment_term')) or '')),
                 ('Enrollment priority',
                  t(ENROLLMENT_PRIORITIES.get(profile.get('enrollment_priority')) or '')),
                 ('Enrollment date', long_day(profile['enrollment_date'], padded=True)
                  if profile.get('enrollment_date') else t('Not given'))]
        st.html('<dl class="fly-facts">' + ''.join(
            f'<dt>{esc(t(label))}</dt><dd>{esc(value)}</dd>' for label, value in facts) + '</dl>')
        st.button(t('Edit in Profile setup'), key='flyover_profile_edit', on_click=_start_editing,
                  icon=':material/edit:')
    with st.container(key='fly_profile_progress'):
        st.subheader(t('Progress'))
        columns = st.columns(4)
        for column, status in zip(columns, ('Completed', 'In Progress', 'Ready', 'Blocked'),
                                  strict=True):
            column.metric(t(STATUS_LABELS[status]),
                          sum(task['status'] == status for task in _counted(tasks)))
        if upcoming := active_task(tasks):
            st.markdown(f'**{t("Next step:")}** {task_title(upcoming)}')
            st.button(t('Open its checklist'), key='flyover_profile_next', type='primary',
                      on_click=go, args=('checklist', upcoming['id']))
        else:
            st.success(t('Every step is completed.'))
    with st.container(key='fly_profile_more'):
        st.subheader(t('Handoffs'))
        # Streamlit forgets a widget's value once it's off screen, so the choice is copied to
        # its own key (like Settings' toggles) and survives going back to the other pages.
        st.toggle(t('Include my email in handoffs'), key='flyover_handoff_email_widget',
                  value=bool(st.session_state.get('flyover_handoff_email')),
                  on_change=_keep_handoff_email,
                  help=t('Adds your email under your name in the email Flyover writes for you. '
                       'Off by default; it never goes to the AI and nothing is sent.'))
    st.caption(t('Everything here lives in this browser session. Sign out (in Settings) clears it.'))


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
    found = next((m.group().rstrip('.') for text in texts if (m := EMAIL.search(text))), None)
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
        task = next((item for item in st.session_state['flyover_data']['workflow']
                     if item['id'] == task_id), None)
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
    st.html(stylesheet('style.css'))  # read from disk once per process, not every rerun
    if st.session_state.get('flyover_reduce_motion'):
        st.html(stylesheet('reduce-motion.css'))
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
    route_from_url()
    if not entered() or st.session_state.get('flyover_page') == 'welcome':
        # The welcome page: the same header as every page, then the hero, the language and
        # the sign-in card ("Try the CRC demo", or the visitor's own details). Someone
        # already aboard (the logo, or Back) gets "Continue to your route" in its place.
        write_url('welcome')
        with _header('signin'):
            st.caption(t('Open your route to ask Airshow about a step.') if entered()
                       else t('Airshow can answer once your workflow has loaded.'))
        render_signin(api_url)
        _tour('signin')
        return
    # One page id, normalised once, drives the header and the dispatch below.
    page = st.session_state['flyover_page'] = destination(st.session_state.get('flyover_page'))
    write_url(page)
    panel = _header(page)
    if 'flyover_data' not in st.session_state:
        try:
            # No workflow kept for this session (a reload, say): rebuild the demo student's
            # on the scenario date.
            st.session_state['flyover_data'] = client.start_demo(
                api_url, DEMO_PROFILE, SCENARIO_AS_OF.isoformat())
        except (requests.RequestException, ValueError):
            with panel:
                st.caption(t('Airshow can answer once your workflow has loaded.'))
            st.error(t('Could not load your workflow. Check that the API is running and try again.'))
            st.button(t('Retry'), key='flyover_retry')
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
                st.warning(t('Sample data. Do not rely on it.'))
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
        st.button(t('Updates and credits'), key='flyover_footer_updates', type='tertiary',
                  on_click=go, args=('updates',))
    if note := translation_note():
        st.caption('🌐 ' + note)
    st.html(f'<footer class="flyover-footer">{esc(t("Flyover · A little preparation. A world of possibility."))}</footer>')
