"""Flyover's route page (T3, split from flyover.py): the stops of the student's journey,
each with its status control, and the route's calendar view.
"""

import calendar
import re
from datetime import date, time, timedelta

import requests
import streamlit as st

from . import flyover_client as client
from .flyover_appointments import (
    clock,
    short_clock,
)
from .flyover_art import (
    flight_map,
)
from .flyover_checklist import (
    route_dates,
)
from .flyover_i18n import (
    day_heading,
    month_year,
    t,
    task_title,
    weekday,
)
from .flyover_state import (
    active_task,
    due_note,
    map_piece_count,
    map_progress,
    task_queue,
)
from .flyover_ui import (
    ROUTE_VIEW,
    SAVE_FAILED,
    SEMESTERS,
    TASK_KEY,
    _board,
    _cal_pick,
    _calendar_button,
    _category_chip,
    _counted,
    _days_left,
    _due_links,
    _prereq_dialog,
    _priority_chip,
    _registration_info,
    _resolve_section,
    _route_groups,
    _select_task,
    _semester,
    _state_chip,
    _status_control,
    _status_feedback,
    _status_mark,
    _stop_extras,
    _when_line,
    esc,
    go,
    selected_task_id,
)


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
            st.html(f'<div class="gate-step" {marker}>{esc(_step_label(task, tasks))}</div>'
                    + _board(task_title(task), changing)
                    + f'<div class="fly-gate-meta">{_category_chip(task)}{_priority_chip(task)}'
                    + f'{_state_chip(task)}{_stop_extras(task)}'
                    + f'{_status_mark(task, "flyover_status")}</div>'
                    + _when_line(task, by_id, data['as_of']))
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

            def gate_trailing() -> None:
                if task['priority'] != 'Required' and task['status'] != 'Completed':
                    reason = client.skip_blocker(data, task['id'])
                    st.button(t('Skip this step'), key='flyover_skip', type='tertiary',
                              icon=':material/do_not_disturb_on:', disabled=bool(reason),
                              help=t(reason) if reason else t(SKIP_HELP), on_click=_skip,
                              args=(api_url, task['id'], True))
                _calendar_button([task], 'fly_ics_task', t('Add to calendar'), f'{task["id"]}.ics')
                st.space('stretch')
                st.button(t('View checklist'), key='flyover_checklist', on_click=go, type='tertiary',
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
        # The API's answer is already in `data`; the feedback below only describes it.
        _status_feedback(data, boarding)
        head, meter = st.columns([2, 1], vertical_alignment='bottom')
        with head:
            st.subheader(t('Your route'))
            st.caption(t('{pieces} of 3 route pieces assembled · Open any stop to see what it '
                         'needs. A step that another one needs always comes before it.',
                         pieces=pieces))
            # List (the route as it was) or Calendar (your own dates across every task).
            if st.session_state.get(ROUTE_VIEW) not in ROUTE_VIEWS:
                st.session_state[ROUTE_VIEW] = 'list'
            st.segmented_control(t('Show your route as'), list(ROUTE_VIEWS), key=ROUTE_VIEW,
                                 format_func=lambda key: t(ROUTE_VIEWS[key]),
                                 label_visibility='collapsed', selection_mode='single')
        with meter:
            width = 100 * done / len(counted) if counted else 0
            skipped = len(tasks) - len(counted)
            meter_text = t('{done} of {total} steps complete · {ahead} still ahead', done=done,
                           total=len(counted), ahead=len(counted) - done)
            st.html(f'<div class="fly-meter" role="status"><b>{esc(meter_text)}</b>'
                    + (f'<small>{esc(t("{count} skipped", count=skipped))}</small>' if skipped else '')
                    + f'<div class="bar"><span style="width:{width:.0f}%"></span></div></div>')
        # The assembling map: a banner under the heading, never behind the steps' text.
        st.html(flight_map(progress, animate=done > previous_done and not st.session_state.get('flyover_reduce_motion'),
                           previous=map_progress(previous_done, len(counted))))
        if not tasks:
            st.info(t('No workflow steps are available. Generate a profile or try again.'))
            return
        if active_task(tasks) is None:
            st.success(t('Your checklist is complete. Confirm requirements with the relevant offices before your visit.'))
        days = [d for item in counted if (d := _days_left(item, data['as_of'])) is not None]
        overdue, soon = sum(d < 0 for d in days), sum(0 <= d <= 7 for d in days)
        if overdue or soon:
            parts = ([f'<span class="fly-due over">{esc(t("{count} overdue", count=overdue))}</span>']
                     if overdue else []) + (
                [f'<span class="fly-due soon">{esc(t("{count} due in the next 7 days", count=soon))}</span>']
                if soon else [])
            st.html(f'<div class="fly-due-summary">{"".join(parts)}</div>')
        _calendar_button(counted, 'fly_ics_all', t('Add all dates to calendar'), 'flyover-dates.ics')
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
                st.html(f'<div class="fly-route-label">{esc(t(heading))} '
                        f'<span class="count">{len(items)}</span></div>'
                        + (f'<p class="fly-route-note">{esc(t(note))}</p>' if note else ''))
                for task in items:
                    _route_stop(data, task, api_url, boarding)
    by_id = {task['id']: task for task in tasks}
    if (opened := st.session_state.pop('flyover_prereq_open', None)) in by_id:
        _prereq_dialog(by_id[opened], by_id)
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


def _open_prereqs(task_id: str) -> None:
    st.session_state['flyover_prereq_open'] = task_id
    st.session_state['flyover_quote'] = st.session_state.get('flyover_quote', -1) + 1
