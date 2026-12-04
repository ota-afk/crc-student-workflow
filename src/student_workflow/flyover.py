"""Flyover's app shell: the header, Settings, the Airshow chat, the tour and render_app.

render_app shows one page at a time. The pages are in flyover_workflow.py (the route),
flyover_checklist_page.py (Checklist), flyover_profile.py (profile, Profile and Updates) and
flyover_handoff.py (Office handoff); what several pages share is in flyover_ui.py. (T3 split
this file, once page 1 and page 2 in one, into those modules.)
"""

import json
import os
import re

import requests
import streamlit as st

from . import flyover_client as client
from .flyover_art import (
    logo,
    stylesheet,
    svg_asset,
)
from .flyover_checklist_page import (
    _checklist_page,
)
from .flyover_handoff import (
    _assistant,
)
from .flyover_i18n import (
    LANGUAGES,
    lang,
    language_picker,
    t,
    translation_note,
)
from .flyover_profile import (
    EDITING_KEY,
    _profile,
    _profile_page,
    _updates,
)
from .flyover_scenario import (
    DEMO_PROFILE,
    SCENARIO_AS_OF,
    long_date,
    notice_html,
)
from .flyover_signin import (
    entered,
    masked,
    render_signin,
    sign_out,
)
from .flyover_tour import tour_script
from .flyover_ui import (
    DESTINATIONS,
    _source_rows,
    _status_feedback,
    destination,
    esc,
    go,
    selected_task_id,
)
from .flyover_workflow import (
    _workflow,
)
from .frontend_state import sync_profile_context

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
# What POST /assistant hears as page_context (a display hint; see the contract).
PAGE_CONTEXT = {'workflow': 'journey', 'handoff': 'airshow'}  # every other page: 'readiness'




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

    Order: logo (back to the route), AI Help, Settings. Other pages are reached where they
    belong: a task from its route stop, the profile from the profile bar or Settings, the
    office handoff from a task, Updates and credits from Settings and the footer.
    """
    with st.container(key='flyover_header'):
        brand, ai, language, gear = st.columns([6.4, 1, 1, 1], vertical_alignment='center')
        with brand, st.container(key='flyover_home_box'):
            st.image(logo(), width=185)
            # A see-through button over the logo (style.css), named for screen readers.
            st.button(t('Back to your route'), key='flyover_home', on_click=go, args=('workflow',))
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
    if not entered():
        # The welcome page: the same header as every page, then the hero, the language and
        # the sign-in card ("Try the CRC demo", or the visitor's own details).
        with _header('signin'):
            st.caption(t('Airshow can answer once your workflow has loaded.'))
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
