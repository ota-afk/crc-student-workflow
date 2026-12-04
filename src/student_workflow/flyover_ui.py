"""Building blocks several Flyover pages share (T3, split from flyover.py).

Navigation, the status control and its feedback board, chips and badges, source links, step
progress, appointments and the prerequisites dialog. It imports no page module, so every page
(and the shell, flyover.py) can import it without an import cycle.
"""

import html
import re
from datetime import date, time
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests
import streamlit as st

from . import flyover_client as client
from .flyover_appointments import (
    HOURS_NOT_CONFIRMED,
    clock,
    hours_summary,
    upcoming_closures,
    visit_hours,
)
from .flyover_calendar import calendar_file
from .flyover_checklist import (
    document_groups,
    task_actions,
)
from .flyover_i18n import (
    long_day,
    medium_day,
    short_day,
    step_text,
    t,
    task_title,
)
from .flyover_signin import (
    ENROLLMENT_PRIORITIES,
    ENROLLMENT_TERMS,
)
from .flyover_state import (
    active_task,
    task_queue,
)
from .frontend import safe_url, source_verified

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
# Session-level state, never a widget key: the one task every page shows (flyover_detail).
TASK_KEY = 'flyover_detail'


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
            st.button(t('Mark as done'), key=widget + ':done', type='primary',
                      icon=':material/check:', on_click=_set_status,
                      args=(api_url, task['id'], 'Completed'),
                      help=t('Completion is self-reported; prerequisites are enforced by the API.'))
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


ROUTE_VIEW = 'fly_route_view'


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


def _semester(profile: dict, as_of: str) -> str:
    """The student's term from Profile setup; with none, the term the workflow's date is in."""
    term = profile.get('enrollment_term')
    if term in SEMESTERS:
        return term
    return 'spring_2027' if date.fromisoformat(as_of) >= date(2027, 1, 1) else 'fall_2026'


def _cal_pick(key: str, value) -> None:
    st.session_state[key] = value


def _fact_rule_ids(task: dict, field: str, text: str) -> list[str]:
    guide = task.get('before_you_go') or {}
    return [c['rule_id'] for c in guide.get('citations') or []
            if c.get('field') == field and c.get('text') == text]


def _step_links(task: dict, rule_id: str) -> str:
    return ''.join(f' [{t("Source")} ↗]({url})' for source in task.get('sources') or []
                   if source.get('rule_id') == rule_id and (url := safe_url(source.get('url'))))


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


def _step_items(task: dict) -> list[tuple[str, str, str]]:
    """(key, kind, label) for every tickable item: the task's steps, and its documents as
    Prepare items, so "what to bring" lives in the same list."""
    guide = task.get('before_you_go') or {}
    # A document a step already covers (same source) is not listed twice.
    step_rules = {step['rule_id'] for step in _task_step_list(task)}
    items = [(f'flyover_doc:{task["id"]}:{doc}', 'prepare',
              (doc if doc.lower().startswith('bring') else t('Bring: {item}', item=doc))
              + _fact_links(task, 'required_documents', doc))
             for doc in dict.fromkeys(guide.get('required_documents') or [])
             if not set(_fact_rule_ids(task, 'required_documents', doc)) <= step_rules]
    items += [(f'flyover_step:{task["id"]}:{step["id"]}', step['kind'],
               step_text(task['id'], step) + _step_links(task, step['rule_id']))
              for step in _task_step_list(task)]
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


PACIFIC = ZoneInfo('America/Los_Angeles')


def _reminders() -> list[dict]:
    """Reminders scheduled in this session: Resend holds them, we keep their IDs to cancel."""
    return st.session_state.setdefault('flyover_reminders', [])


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
    """🏫 School, 🛂 Immigration, 🚗 DMV, 🏦 Bank or 💼 SSN & work; '' = no category."""
    category = task.get('category') or ''
    if category not in CATEGORIES:
        return ''
    icon, label = CATEGORIES[category]
    return f'<span class="fly-cat {category}">{icon} {esc(t(label))}</span>'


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
