"""Talk to the office (POST /handoff and its page): the student's questions in any language
become English for a phone call, a visit or an email; follow-up questions first when the
office would need more. Names and numbers never reach the model; high-risk questions don't
either. With no OpenAI key the API answers in demo mode (English and suggested questions)."""

from types import SimpleNamespace

import pytest
from test_flyover_app import APP, go_to, live, open_checklist, signed_in_app  # noqa: F401
from test_live_api import KEY
from test_streamlit import values

from student_workflow import handoff_ai
from student_workflow.handoff_ai import Draft, draft_handoff, email_parts, spoken_script

DMV, CHECKIN = 'task_dmv_id', 'task_school_checkin'
TITLE, OFFICE = 'Apply for a California REAL ID card', 'California DMV, Sacramento South'


class FakeModel:
    """Stands in for the OpenAI client: records each call and returns a fixed Draft."""

    def __init__(self, draft: Draft | None):
        self.draft, self.calls = draft, []
        self.responses = SimpleNamespace(parse=self._parse)

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(output_parsed=self.draft)


def ai(draft, **kwargs):
    model = FakeModel(draft)
    result = draft_handoff(kwargs.pop('message', ''), kwargs.pop('presets', []),
                           kwargs.pop('answers', []), task_title=TITLE, office=OFFICE,
                           client=model, model='test-model')
    return result, model


@pytest.fixture(autouse=True)
def no_real_model(monkeypatch):
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    monkeypatch.delenv('OPENAI_MODEL', raising=False)


# ---- The content (handoff_ai) ----

def test_the_model_writes_english_points_with_a_translation_back():
    draft = Draft(language='Chinese (Traditional)', topic_en='my California REAL ID application',
                  points_en=['Do I need an appointment?', 'What is the fee?'],
                  points_back=['我需要預約嗎？', '費用是多少？'])
    result, model = ai(draft, message='我要預約嗎？費用多少？')
    assert (result.status, result.mode, result.points_back) == ('ready', 'ai', ['我需要預約嗎？', '費用是多少？'])
    call = model.calls[0]
    assert call['store'] is False and TITLE in call['instructions']
    assert '我要預約嗎' in call['input']


def test_the_model_can_ask_follow_up_questions_but_not_forever():
    asking = Draft(follow_up=['你想辦 REAL ID 還是駕照？'], language='Chinese', topic_en='x')
    result, _ = ai(asking, message='我想去 DMV')
    assert (result.status, result.follow_up) == ('ask', ['你想辦 REAL ID 還是駕照？'])
    # After two rounds of answers the model is told not to ask, and a stray question is ignored.
    asking.points_en, asking.points_back = ['I would like a REAL ID card.'], ['我想辦 REAL ID。']
    answers = [('q1', 'REAL ID'), ('q2', 'no SSN')]
    result, model = ai(asking, message='我想去 DMV', answers=answers)
    assert result.status == 'ready' and 'Do not ask follow-up questions' in model.calls[0]['instructions']


@pytest.mark.parametrize('text', ['Can I get a work permit for my OPT?', '我想問我的工作簽證'])
def test_high_risk_questions_never_reach_the_model(text):
    result, model = ai(Draft(language='x', topic_en='x'), message=text)
    assert result.dso and result.points_en == [handoff_ai.DSO_POINT] and not model.calls


@pytest.mark.parametrize('text', ['My name is Mei, I need an ID', '我叫小明，我想辦 ID',
                                  'my passport is X1234567', 'call me at 916 555 0100'])
def test_names_and_numbers_never_reach_the_model(text):
    result, model = ai(Draft(language='x', topic_en='x'), message=text)
    assert result.status == 'rephrase' and not model.calls


def test_a_number_the_model_adds_is_never_shown():
    draft = Draft(language='English', topic_en='my ID', points_en=['My SEVIS ID is N0012345678.'],
                  points_back=['x'])
    assert ai(draft, message='I need an ID')[0].status == 'error'


def test_demo_mode_uses_english_and_the_suggested_questions():
    result = draft_handoff('Do I need an appointment?', ['What is the fee?'], [],
                           task_title=TITLE, office=OFFICE)
    assert (result.mode, result.points_en) == ('demo', ['What is the fee?', 'Do I need an appointment?'])
    asked = draft_handoff('我想去 DMV', [], [], task_title=TITLE, office=OFFICE)
    assert asked.status == 'ask' and 'English' in asked.follow_up[0]


def test_scripts_keep_placeholders_and_add_the_student_id_only_for_school_offices():
    content = {'topic_en': 'my check-in', 'points_en': ['When can I come in?']}
    school = spoken_script(content, institution='Cosumnes River College', greeting='Good morning',
                           in_person=False, school_office=True)
    assert school.startswith('Good morning. My name is [Your name], and I am a new F-1')
    assert 'My student ID is [Your student ID].' in school and "I'm calling about my check-in." in school
    dmv = spoken_script(content, institution='CRC', greeting='Good afternoon', in_person=True,
                        school_office=False)
    assert '[Your student ID]' not in dmv and "I'm here about my check-in." in dmv
    subject, body = email_parts(content, institution='CRC', office='CRC Admissions', school_office=True)
    assert subject == 'Question about my check-in ([Your student ID])'
    assert body.startswith('Dear CRC Admissions team,') and body.endswith('Best regards,\n[Your name]')


# ---- The API ----

def test_the_api_answers_in_demo_mode_and_checks_the_task(live):  # noqa: F811
    body = {'task_id': DMV, 'as_of': '2026-08-14', 'office': OFFICE, 'message': 'Do I need an appointment?',
            'student_profile': {'institution': 'Cosumnes River College', 'visa_type': 'F-1',
                                'arrival_date': '2026-08-11', 'has_ssn': False, 'school_id': 'crc'}}
    headers = {'X-API-Key': KEY}
    reply = live.client.post('/handoff', json=body, headers=headers)
    assert reply.status_code == 200 and reply.json()['status'] == 'ready'
    assert live.client.post('/handoff', json={**body, 'task_id': 'task_nope'},
                            headers=headers).status_code == 404
    assert live.client.post('/handoff', json={**body, 'presets': ['q'] * 7},
                            headers=headers).status_code == 422


# ---- The page ----

def handoff_page(app, task_id=DMV):
    return go_to(open_checklist(app, task_id), 'handoff')


def test_the_task_page_opens_its_handoff(live):  # noqa: F811
    app = handoff_page(signed_in_app(APP))
    assert 'Talk to the office' in values(app.subheader)
    assert f'For: {TITLE}' in values(app.caption)
    assert app.button_group(key=f'fly_ho_office:{DMV}').options  # two DMV offices to choose from


def test_suggested_questions_alone_make_the_three_versions(live):  # noqa: F811
    app = handoff_page(signed_in_app(APP))
    pills = app.button_group(key=f'fly_ho_presets:{DMV}')
    pills.set_value([pills.options[0]]).run()
    app.button(key='fly_ho_presets_only').click().run()
    assert not app.exception
    code = [c.value for c in app.code]
    assert any(c.startswith('Good ') and '[Your name]' in c and "I'm calling about" in c for c in code)
    assert any("I'm here about" in c for c in code)
    assert any(c.startswith('Question about') for c in code)
    assert any(b.label == 'Open in your email app' for b in app.get('link_button'))
    assert [p for p, _ in live.posts() if p == '/assistant'] == []  # nothing goes to the chat


def test_a_question_in_another_language_gets_a_follow_up_then_the_script(live):  # noqa: F811
    app = handoff_page(signed_in_app(APP))
    app.chat_input[0].set_value('我想問要不要預約').run()
    assert any('English' in v for v in values(app.markdown))  # demo mode asks again
    app.chat_input[0].set_value('Do I need an appointment?').run()
    assert any('Do I need an appointment?' in c for c in [c.value for c in app.code])


def test_a_number_is_turned_away_and_start_over_clears_the_chat(live):  # noqa: F811
    app = handoff_page(signed_in_app(APP))
    app.chat_input[0].set_value('My SEVIS is N0012345678').run()
    assert any(v.startswith('Please leave out your name and any numbers') for v in values(app.markdown))
    sent = [body for path, body in live.posts() if path == '/handoff']
    assert sent and 'student@example.com' not in str(sent)
    app.button(key='fly_ho_reset').click().run()
    state = app.session_state['flyover_handoffs'][DMV]
    assert (state['message'], state['result'], state['note']) == ('', None, None)


def test_reduce_motion_renders_the_flight_without_scrubbing(live):  # noqa: F811
    app = signed_in_app(APP)
    app.session_state['flyover_reduce_motion'] = True
    html_text = str([e.value for e in handoff_page(app).get('html')])
    assert 'fly-runway is-static' in html_text and 'animation:none' in html_text


def test_see_an_example_plays_a_sample_conversation_without_the_api(live):  # noqa: F811
    app = handoff_page(signed_in_app(APP))
    before = len(live.posts())
    app.button(key='fly_ho_sample').click().run()
    assert not app.exception
    assert len(live.posts()) == before  # written in advance: no API call
    shown = ' '.join(values(app.markdown))
    assert 'Quiero sacar la REAL ID' in shown and 'Solo la tarjeta' in shown  # message, answer
    assert any(c.startswith('Sample: this conversation was written in advance') for c in values(app.caption))
    code = ' '.join(c.value for c in app.code)
    assert 'my first California REAL ID card' in code and '[Your name]' in code
    assert any('No tengo número de Seguro Social' in v for v in values(app.markdown))  # back
    assert any('What this says in Spanish' in e.label for e in app.expander)


@pytest.mark.parametrize('task_id', ['task_school_checkin', 'task_dmv_id', 'task_bank_account',
                                     'task_ssn_application', 'task_i94_retrieval'])
def test_every_sample_has_matching_english_and_spanish_points(task_id):
    result = handoff_ai.sample_for(task_id)['result']
    assert len(result['points_en']) == len(result['points_back']) >= 2
    assert all(p.isascii() for p in result['points_en'])
    assert not any(ch.isdigit() for p in result['points_en'] for ch in p)  # no numbers, no IDs
