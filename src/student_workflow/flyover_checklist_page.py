"""Flyover's Checklist page (T3, split from flyover.py): one task's header, its step cards
and guide, what to bring, office hours and calendar, the appointment and its reminders.

The pure helpers behind it (no Streamlit) stay in flyover_checklist.py.
"""

import calendar
import uuid
from datetime import date, datetime, time, timedelta

import streamlit as st
import streamlit.components.v1 as components

from . import flyover_client as client
from .flyover_appointments import (
    appointment_check,
    day_status,
)
from .flyover_art import (
    clouds_html,
    lowpoly_img,
)
from .flyover_checklist import (
    booking_link,
    booking_state,
    next_unfinished,
    other_open_tasks,
    phone_link,
    revealed_steps,
    search_offices,
    task_actions,
    task_number,
)
from .flyover_i18n import (
    day_heading,
    lang,
    month_year,
    t,
    task_title,
    weekday,
)
from .flyover_signin import (
    masked,
)
from .flyover_state import (
    due_note,
)
from .flyover_ui import (
    PACIFIC,
    ROUTE_VIEW,
    SEMESTERS,
    STATUS_LABELS,
    _appointment,
    _appointment_text,
    _cal_pick,
    _calendar_button,
    _category_chip,
    _due_links,
    _fact_links,
    _fact_rule_ids,
    _fact_tags,
    _prereq_dialog,
    _priority_chip,
    _registration_info,
    _reminders,
    _resolve_section,
    _route_groups,
    _select_task,
    _semester,
    _set_status,
    _source_tags,
    _state_chip,
    _status_control,
    _status_mark,
    _step_items,
    _step_state,
    _stop_extras,
    _task_step_list,
    _when_line,
    esc,
    go,
    selected_task_id,
    source_label,
    step_progress,
)
from .frontend import source_verified

VISIT_FACTS = [('How to book', 'appointment_rules'), ('Phone', 'phone'), ('Fees', 'fees'),
               ('Hours', 'hours')]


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


def _visit_fact(task: dict, label: str, field: str, value: str, shown: str | None = None) -> None:
    """A visit fact as sourced, with its evidence one click away (never a repeated badge).
    `shown` is how to display it (a phone number as a call link); sources match `value`."""
    st.markdown(f'**{t(label)}:** {shown or value}' + _fact_tags(task, field, value),
                unsafe_allow_html=True)
CAL_LEGEND = (('open', 'Open'), ('closed', 'Holiday or closed'), ('weekend', 'Weekend'),
              ('unknown', 'Not confirmed'))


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
    labels = {key: label for key, _, label in items}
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
                done[step['id']] = st.checkbox(labels[key], key=key)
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


def _bag_items(task: dict) -> list[tuple[str, str]]:
    """(key, label) for every document to bring. Unlike the steps list, a document a step
    also mentions is listed here too: the steps say what to do, this is what to pack."""
    docs = dict.fromkeys((task.get('before_you_go') or {}).get('required_documents') or [])
    return [(f'flyover_doc:{task["id"]}:{doc}',
             (doc if doc.lower().startswith('bring') else t('Bring: {item}', item=doc))
             + _fact_links(task, 'required_documents', doc)) for doc in docs]


def _before_you_go(task: dict) -> None:
    """The documents to bring, ticked off as the student packs them (kept for this session)."""
    docs = _bag_items(task)
    store = st.session_state.setdefault('documents_on_hand', {}).setdefault(task['id'], {})
    with st.container(key='fly_cl_bag'):
        st.markdown(t('#### Before you go'))
        if not docs:
            st.caption(t('No documents are listed for this task.'))
            return
        for key, label in docs:
            name = key.split(':', 2)[2]
            if key not in st.session_state:
                st.session_state[key] = store.get(name, False)
            store[name] = st.checkbox(label, key=key)
        packed = sum(1 for key, _ in docs if store.get(key.split(':', 2)[2]))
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


def _when(iso: str) -> str:
    return f'{datetime.fromisoformat(iso).astimezone(PACIFIC):%a %b %d, %I:%M %p} Pacific'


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
