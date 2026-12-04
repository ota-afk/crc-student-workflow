"""Flyover's first screen: try the CRC demo in one click, or start with your own details.

There are no accounts. "Try the CRC demo" needs no email and no password: it builds the
synthetic demo student's workflow on the scenario date (flyover_scenario.py). "Use your own
details" asks the profile questions and an email, which is used only for reminders the
student asks for; it stays in this browser session, never reaching the workflow API or the
model. There is no password field: a public demo has no reason to collect one. Both paths
build the first workflow through the API on the scenario date, so the public walkthrough
always tells the same, explicitly dated story.
"""

import re
from datetime import date

import requests
import streamlit as st

from . import flyover_client as client
from .flyover_i18n import language_select, long_day, t
from .flyover_scenario import DEMO_PROFILE, SCENARIO_AS_OF
from .flyover_welcome import (
    carousel_html,
    desk_html,
    hero_copy_html,
    rule_html,
    section_heading_html,
)

# One @, something before it, a dot after it, no spaces: catches typos, not a full RFC check.
EMAIL_SHAPE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
EMAIL_MAX = 254  # the longest an email address can be
# Never a real student ID: the workflow only needs some identifier for this session.
SESSION_STUDENT_ID = 'flyover_session'
ENROLLMENT_TERMS = {None: 'Choose a term', 'fall_2026': 'Fall 2026',
                    'spring_2027': 'Spring 2027'}
ENROLLMENT_PRIORITIES = {
    None: "I don't know yet", '0': 'Priority 0', '0.5': 'Priority .5',
    '0.75': 'Priority .75', '1': 'Priority 1', '1.1': 'Priority 1.1',
    '1.2': 'Priority 1.2', '1.3': 'Priority 1.3', '1.4': 'Priority 1.4',
    '2': 'Priority 2', '3': 'Priority 3',
    'open_by_appointment': 'Open enrollment by appointment', 'open': 'Open enrollment',
}
# Schools whose own enrollment rules (registration dates, payment deadlines) are in
# data/rules/rules.json. The term and priority choices above are Los Rios/CRC's, so any
# other school gets no enrollment questions rather than another school's options.
SCHOOLS_WITH_ENROLLMENT = {'crc'}
# Flyover's guidance is written for F-1 students only, so there is nothing to choose.
VISA_TYPE = 'F-1'
F1_ONLY = 'Flyover currently supports F-1 students in California.'


def has_enrollment_info(school_id: str | None) -> bool:
    return school_id in SCHOOLS_WITH_ENROLLMENT


STUDENT_TYPES = {'new': 'New F-1 student', 'transfer': 'Transferring from a U.S. school'}
DMV_GOALS = {None: 'Not sure yet', 'id_card': 'A California ID card',
             'driver_license': 'A driver’s license'}


def arrival_fields(prefix: str, saved: dict, default_arrival: str) -> dict:
    """Step 1's questions after School, the same on sign-in and Profile setup.

    Each answer chooses steps or a deadline in the workflow (see data/rules/rules.json).
    Returns the profile fields, with dates still as date objects (None = not given).
    """
    first, second = st.columns(2)
    with first:
        arrival = st.date_input(t('Arrival date'), key=f'{prefix}_arrival',
                                value=date.fromisoformat(saved.get('arrival_date') or default_arrival))
    with second:
        start = saved.get('program_start_date')
        program_start = st.date_input(
            t('Program start date (optional)'), key=f'{prefix}_program_start',
            value=date.fromisoformat(start) if start else None,
            help=t('The program start date printed on your Form I-20. Used to work out your '
                 'check-in deadline.'))
    student_type = st.radio(
        t('Are you new to the U.S. or transferring?'), list(STUDENT_TYPES), horizontal=True,
        index=list(STUDENT_TYPES).index(saved.get('student_type') or 'new'),
        format_func=lambda key: t(STUDENT_TYPES[key]), key=f'{prefix}_student_type',
        help=t('Transferring means moving your F-1 record from another U.S. school. Your '
             'check-in deadline is different.'))
    ssn = st.radio(t('Do you have an SSN?'), ['No', 'Yes'], horizontal=True, format_func=t,
                   index=int(bool(saved.get('has_ssn'))), key=f'{prefix}_ssn',
                   help=t('Yes or no only. Never enter the number.'))
    job = st.radio(t('Do you have an on-campus job or job offer?'), ['No', 'Yes'], horizontal=True,
                   format_func=t,
                   index=int(bool(saved.get('has_campus_job'))), key=f'{prefix}_campus_job',
                   help=t('F-1 students can usually get an SSN only with a job. With one and no '
                        'SSN yet, Flyover adds the SSN application step.'))
    goal = saved.get('dmv_goal')
    dmv_goal = st.selectbox(
        t('What do you need from the DMV?'), list(DMV_GOALS),
        index=list(DMV_GOALS).index(goal if goal in DMV_GOALS else None),
        format_func=lambda key: t(DMV_GOALS[key]), key=f'{prefix}_dmv_goal',
        help=t('A driver’s license adds the driving steps; an ID card is for identification only.'))
    return {'arrival_date': arrival, 'program_start_date': program_start,
            'student_type': student_type, 'has_ssn': ssn == 'Yes',
            'has_campus_job': job == 'Yes', 'dmv_goal': dmv_goal}


def arrival_draft(answers: dict) -> dict:
    """The answers as profile values: ISO dates. Call only once arrival_date is set."""
    return {**answers, 'arrival_date': answers['arrival_date'].isoformat(),
            'program_start_date': answers['program_start_date'].isoformat()
            if answers['program_start_date'] else None}


PROFILE_ANSWERS = ('school_id', 'visa_type', 'arrival_date', 'program_start_date', 'student_type',
                   'has_ssn', 'has_campus_job', 'dmv_goal')


def profile_answers(draft: dict) -> dict:
    """Step 1's answers as the profile fields that go to the workflow API."""
    return {key: draft.get(key) for key in PROFILE_ANSWERS}


def step_label(step: int, title: str) -> None:
    st.caption(t('Step {step} of 2 · {title}', step=step, title=t(title)))


def arrival_summary(draft: dict, institution: str) -> None:
    """Step 1's answers, shown above step 2 so the student sees what they chose."""
    ssn = t('has an SSN') if draft['has_ssn'] else t('no SSN yet')
    kind = t(STUDENT_TYPES[draft.get('student_type') or 'new']).lower()
    st.caption(f'{institution} · {draft["visa_type"]} · {kind} · '
               + t('arrives {date}', date=long_day(draft['arrival_date'])) + f' · {ssn}')


def enrollment_fields(prefix: str, school_id: str | None, institution: str,
                      defaults: dict) -> tuple:
    """Step 2's questions, which depend on the school. Returns (term, priority, enrolled)."""
    if not has_enrollment_info(school_id):
        st.info(t('Flyover doesn’t have enrollment terms or priority dates for {school} yet. '
                  'Check your school’s registration page or ask its international student '
                  'office. You can still build your workflow.', school=institution))
        return None, None, None
    term_default = defaults.get('enrollment_term')
    priority_default = defaults.get('enrollment_priority')
    term = st.selectbox(
        t('Enrollment term'), list(ENROLLMENT_TERMS),
        index=list(ENROLLMENT_TERMS).index(term_default if term_default in ENROLLMENT_TERMS else None),
        format_func=lambda key: t(ENROLLMENT_TERMS[key]), key=f'{prefix}_term',
        help=t('Choose the semester these classes belong to.'))
    priority = st.selectbox(
        t('Enrollment priority'), list(ENROLLMENT_PRIORITIES),
        index=list(ENROLLMENT_PRIORITIES).index(
            priority_default if priority_default in ENROLLMENT_PRIORITIES else None),
        format_func=lambda key: t(ENROLLMENT_PRIORITIES[key]), key=f'{prefix}_priority',
        help=t('Use the priority listed in eServices. We show your group’s date range; '
             'check eServices for your exact appointment.'))
    enrolled = st.date_input(
        t('Enrollment date (optional)'), key=f'{prefix}_enrollment',
        value=date.fromisoformat(defaults['enrollment_date'])
        if defaults.get('enrollment_date') else None,
        help=t('The day you enrolled in classes. Only used to work out your tuition deadline.'))
    return term, priority, enrolled


SCHOOLS_TTL_SECONDS = 60 * 60  # the directory changes only when the team edits schools.json


@st.cache_data(ttl=SCHOOLS_TTL_SECONDS, show_spinner=False)
def school_directory(api_url: str) -> list[dict]:
    """GET /schools, shared by every visitor for an hour (W1).

    Safe to share across sessions: it is the public school list, with no student data, and
    the cache is keyed by api_url. A failed request raises and is not cached, so Retry asks
    the API again. Streamlit hands each caller its own copy of the list.
    """
    return client.fetch_schools(api_url)


def valid_email(email: str) -> bool:
    return len(email) <= EMAIL_MAX and bool(EMAIL_SHAPE.match(email))


def masked(email: str) -> str:
    """'r***@gmail.com': enough to recognise your own address on screen or in a recording."""
    name, _, domain = email.partition('@')
    return f'{name[:1]}***@{domain}'


def signed_in() -> bool:
    """True when the visitor gave an email (the own-details path); the demo has none."""
    return bool(st.session_state.get('flyover_account'))


def entered() -> bool:
    """True once the visitor is past the first screen, by either path."""
    return signed_in() or bool(st.session_state.get('flyover_demo'))


def sign_out() -> None:
    """Forget everything from this session (profile, progress, chat, free times, email)."""
    st.session_state.clear()
    st.query_params.pop('page', None)  # back to the welcome page's own address


def render_signin(api_url: str) -> None:
    """The welcome page. On success it stores the first workflow, then reruns.

    Layout (the "Welcome" artboard): a hero with the quote and the landmark carousel, a thin
    rule, then "Select your language" and the sign-in card on the left and the information
    desk on the right. The header above it is the same one every page has (flyover.py).
    """
    still = bool(st.session_state.get('flyover_reduce_motion'))
    with st.container(key='flyover_welcome_hero'):
        copy, art = st.columns([1.05, 1], gap='large', vertical_alignment='center')
        with copy:
            st.html(hero_copy_html())
        with art:
            st.html(carousel_html(still), unsafe_allow_javascript=True)
    st.html(rule_html())
    with st.container(key='flyover_welcome'):
        left, right = st.columns([1, 1.1], gap='large')
        with left:
            with st.container(key='flyover_welcome_lang'):
                st.html(section_heading_html())
                language_select('_welcome')
                st.caption(t('You can switch any time from Settings. Official rule text stays '
                             'in English.'))
            if entered():
                _continue_card()
            else:
                _signin_card(api_url)
        with right:
            st.html(desk_html(), unsafe_allow_javascript=True)


def _continue(page: str) -> None:
    st.session_state['flyover_page'] = page
    st.session_state['flyover_scroll'] = 'top'


def _continue_card() -> None:
    """The welcome page for someone already aboard: back to their route, nothing lost."""
    with st.container(key='flyover_signin'):
        st.subheader(t('Welcome back'))
        st.caption(t('Your route and progress are right where you left them.'))
        st.button(t('Continue to your route'), key='flyover_welcome_continue', type='primary',
                  icon=':material/flight_takeoff:', width='stretch', on_click=_continue,
                  args=('workflow',))


def _signin_card(api_url: str) -> None:
    """The sign-in card, as it was: try the demo, or start with your own details."""
    with st.container(key='flyover_signin'):
        st.subheader(t('Welcome aboard'))
        st.caption(t('See how Flyover plans an international student’s first weeks at '
                     'Cosumnes River College. No account or password needed.'))
        # The primary action comes before the school list, so it still works if the
        # school directory is down.
        if st.button(t('Try the CRC demo'), key='flyover_try_demo', type='primary',
                     icon=':material/flight_takeoff:', width='stretch'):
            _start_demo(api_url)
        st.caption(t('A sample F-1 student who arrived {arrived} and enrolled {enrolled}, '
                     'with no steps done yet. Nothing to type.',
                     arrived=long_day(DEMO_PROFILE['arrival_date']),
                     enrolled=long_day(DEMO_PROFILE['enrollment_date'])))
        with st.expander(t('Or use your own details')):
            _own_details_form(api_url)


def _start_demo(api_url: str) -> None:
    """Build the synthetic CRC student's workflow on the scenario date."""
    try:
        with st.spinner(t('Building the demo workflow…')):
            workflow = client.start_demo(api_url, DEMO_PROFILE, SCENARIO_AS_OF.isoformat())
    except (requests.RequestException, ValueError):
        st.error(t('Could not start the demo. Try again in a moment.'))
        return
    st.session_state['flyover_demo'] = True
    st.session_state['flyover_data'] = workflow
    st.session_state['flyover_page'] = 'workflow'  # aboard: the route comes first
    st.session_state['flyover_flash'] = t('Welcome aboard! The demo workflow is ready.')
    st.rerun()


def _own_details_form(api_url: str) -> None:
    try:
        directory = school_directory(api_url)
    except (requests.RequestException, ValueError):
        st.error(t('The school list is unavailable right now. Try again in a minute, or try '
                 'the CRC demo above.'))
        st.button(t('Retry'), key='flyover_signin_retry')
        return
    schools = {s['school_id']: s for s in directory}
    options = list(schools) + [None]
    default = options.index('crc') if 'crc' in options else len(options) - 1
    st.caption(t('Your plan is still worked out as of {date}, the demo’s date, so it matches '
                 'the rest of this walkthrough.', date=long_day(SCENARIO_AS_OF)))
    draft = st.session_state.get('flyover_signin_draft')
    if draft is None:
        _signin_step_one(schools, options, default)
    else:
        _signin_step_two(api_url, draft, schools)


def _signin_step_one(schools: dict, options: list, default: int) -> None:
    """Email and the questions every school shares. "Next" keeps them for step 2."""
    saved = st.session_state.get('flyover_signin_saved', {})
    with st.form('flyover_signin_form', border=False):
        step_label(1, 'About your arrival')
        st.caption(t(F1_ONLY))
        email = st.text_input(t('Email'), key='flyover_signin_email', max_chars=EMAIL_MAX,
                              value=saved.get('email', ''), placeholder=t('you@example.com'),
                              help=t('Used only for reminders you ask for. Kept in this '
                                   'browser session; never sent to the AI.'))
        school_id = st.selectbox(
            t('School'), options, key='flyover_signin_school',
            index=options.index(saved['school_id'])
            if 'school_id' in saved and saved['school_id'] in options else default,
            format_func=lambda key: schools[key]['institution'] if key
            else t('My school is not listed'))
        # The demo's arrival date by default: the walkthrough is set in August 2026.
        answers = arrival_fields('flyover_signin', saved, DEMO_PROFILE['arrival_date'])
        submitted = st.form_submit_button(t('Next'), width='stretch', icon=':material/arrow_forward:')
    st.caption(t('No names, document numbers, passwords or uploads.'))
    if submitted:
        email = email.strip()
        if not valid_email(email):
            st.error(t('Enter a real email address, like you@example.com.'))
            return
        if answers['arrival_date'] is None:
            st.error(t('Choose your arrival date.'))
            return
        draft = {'email': email, 'school_id': school_id, 'visa_type': VISA_TYPE,
                 **arrival_draft(answers)}
        st.session_state['flyover_signin_draft'] = st.session_state['flyover_signin_saved'] = draft
        st.rerun()


def _signin_step_two(api_url: str, draft: dict, schools: dict) -> None:
    """The school's own enrollment questions, then build the workflow."""
    school_id = draft['school_id']
    institution = schools[school_id]['institution'] if school_id in schools else t('School not listed')
    with st.form('flyover_signin_enrollment_form', border=False):
        step_label(2, 'School enrollment')
        arrival_summary(draft, institution)
        term, priority, enrolled = enrollment_fields('flyover_signin', school_id, institution, {})
        back, start = st.columns([1, 2])
        with back:
            went_back = st.form_submit_button(t('Back'), width='stretch',
                                              icon=':material/arrow_back:')
        with start:
            submitted = st.form_submit_button(t('Start with my details'), type='primary',
                                              width='stretch')
    st.caption(t('No names, document numbers, passwords or uploads.'))
    if went_back:
        st.session_state.pop('flyover_signin_draft', None)
        st.rerun()
    if submitted:
        _sign_in(api_url, draft, institution, enrolled, term, priority)


def _sign_in(api_url: str, draft: dict, institution: str, enrolled=None, term=None,
             priority=None) -> None:
    email = draft['email']
    changes = {'student_id': SESSION_STUDENT_ID, **profile_answers(draft),
               'institution': institution,
               'enrollment_date': enrolled.isoformat() if enrolled else None,
               'enrollment_term': term, 'enrollment_priority': priority}
    try:
        with st.spinner(t('Building your workflow…')):
            # The scenario date, never the API's "today": the reproduction this fixes showed
            # an August profile computed on November 17 and marked "Past due".
            workflow = client.generate_workflow(api_url, {}, changes,
                                                as_of=SCENARIO_AS_OF.isoformat())
    except (requests.RequestException, ValueError):
        st.error(t('Could not build your workflow. Try again in a moment.'))
        return
    st.session_state['flyover_account'] = {'email': email}
    st.session_state['flyover_data'] = workflow
    st.session_state['flyover_page'] = 'workflow'  # aboard: the route comes first
    st.session_state['flyover_flash'] = t('Welcome aboard! Your workflow is ready.')
    st.rerun()
