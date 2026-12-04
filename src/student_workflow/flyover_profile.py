"""Flyover's profile (T3, split from flyover.py): the profile panel on the route page, the
Profile page and the Updates page.
"""

from datetime import date

import requests
import streamlit as st

from . import flyover_client as client
from .flyover_art import (
    banner,
)
from .flyover_i18n import (
    long_day,
    t,
    task_title,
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
    masked,
    profile_answers,
    school_directory,
    step_label,
)
from .flyover_state import (
    active_task,
)
from .flyover_ui import (
    STATUS_LABELS,
    TASK_KEY,
    WAITING_KEY,
    _counted,
    esc,
    go,
)

CREDITS_URL = 'https://github.com/ota-afk/crc-student-workflow/blob/main/docs/credits.md'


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
