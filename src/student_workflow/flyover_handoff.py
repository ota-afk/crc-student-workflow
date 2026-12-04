"""Flyover's Office handoff (T3, split from flyover.py): a message to the right office about
one task, written in English from the student's own words.
"""

import re
from datetime import datetime
from urllib.parse import quote, urlencode

import requests
import streamlit as st

from . import flyover_client as client
from . import handoff_ai
from .flyover_art import (
    flight_scene,
)
from .flyover_checklist import (
    phone_link,
)
from .flyover_state import (
    active_task,
)
from .flyover_ui import (
    PACIFIC,
    TASK_KEY,
    go,
)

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
OTHER_OFFICE = 'Another office'  # the preset that asks for its own office name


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
