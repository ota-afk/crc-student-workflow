"""Office handoff (POST /handoff): the student's questions, in any language, as English a
student can read out on the phone or in person, or send as an email.

Plain code writes everything around the questions: the greeting, who the student is, the
office, the thanks, and [placeholders] for the name and student ID, which never reach the
model. The model only (a) asks up to two short follow-up questions, in the student's own
language, when the office couldn't answer without more detail, and (b) rewrites the
student's points as polite English, each with a translation back for the student to check.
It may not add requirements or facts. High-risk questions never reach it, and neither do
names or numbers (docs/ai-data-policy.md).
"""

import os
import re
from typing import Literal

from openai import OpenAI, OpenAIError
from pydantic import BaseModel, Field

from .ai_assistant import (
    HIGH_RISK_REGEXES,
    NAME_REGEXES,
    SENSITIVE_REGEXES,
    openai_client,
)

MAX_MESSAGE_CHARS = 1000
MAX_ROUNDS = 2  # follow-up rounds before the model must write the script anyway
# Numbers and addresses only: words like "passport" or "SSN" are fine in a question.
NUMBER_REGEXES = SENSITIVE_REGEXES[:4]
# Self-introductions in the languages students most often write in.
NAME_INTROS = [re.compile(p) for p in (r'我叫', r'我的名字', r'名字是', r'私の名前', r'제 이름',
                                       r'저는\s*\S+입니다', r'me llamo', r'mi nombre es')]

NAME = '[Your name]'
STUDENT_ID = '[Your student ID]'
DSO_POINT = ('I have a question about my immigration status, and I would like to speak with '
             'a Designated School Official (DSO).')
PHRASES = (
    'Sorry, could you say that again more slowly, please?',
    'Could you spell that for me, please?',
    'Could I email you this question instead?',
    'Thank you. Have a good day!',
)
REPHRASE = ('Please leave out your name and any numbers (student ID, passport, SEVIS, phone or '
            'email). The script already has [boxes] for them, so you can fill them in yourself.')


class Draft(BaseModel):
    """What the model must return."""

    follow_up: list[str] = Field(default_factory=list, max_length=2)
    language: str = Field(min_length=1, max_length=40)
    topic_en: str = Field(min_length=1, max_length=80)
    points_en: list[str] = Field(default_factory=list, max_length=6)
    points_back: list[str] = Field(default_factory=list, max_length=6)


class HandoffContent(BaseModel):
    """The API's answer. status: ask (follow-up questions), ready, rephrase, error."""

    status: Literal['ask', 'ready', 'rephrase', 'error']
    mode: Literal['ai', 'demo']
    message: str | None = None
    follow_up: list[str] = []
    language: str | None = None
    topic_en: str | None = None
    points_en: list[str] = []
    points_back: list[str] = []
    dso: bool = False


def _all_text(message: str, presets: list[str], answers: list[tuple[str, str]]) -> str:
    return '\n'.join([message, *presets, *(answer for _, answer in answers)])


def _has_name(text: str) -> bool:
    return any(r.search(text) for r in NAME_REGEXES + NAME_INTROS)


def _has_numbers(text: str) -> bool:
    return any(r.search(text) for r in NUMBER_REGEXES)


def instructions(task_title: str, office: str, round_number: int) -> str:
    ask = ('You may ask up to 2 short follow-up questions, in the student\'s language, only '
           'if the office could not answer without them (for example, which document or '
           'which kind of card). Never ask for a name, student ID, passport, SEVIS or phone '
           'number, address or email.' if round_number < MAX_ROUNDS else
           'Do not ask follow-up questions. Where a detail is missing, write a short '
           'placeholder in square brackets, such as [the date you enrolled].')
    return (
        'You help an international F-1 student in California talk to an office. '
        f'The step they are working on: "{task_title}". The office: "{office}".\n'
        'Read the student\'s message, the suggested questions they picked and any answers '
        'to earlier follow-up questions. They may write in any language.\n'
        f'{ask}\n'
        'Otherwise return follow_up as an empty list and fill in: language (the student\'s '
        'language, in English, e.g. "Chinese (Traditional)"); topic_en (what they are '
        'contacting the office about, 3 to 8 words, starting with "my" or "the", e.g. "my '
        'California REAL ID application"); points_en (each thing they want to ask or say, '
        'as one polite, simple English sentence; keep every detail they gave and do not '
        'merge or drop any); points_back (each of points_en translated back into the '
        'student\'s language, same order).\n'
        'Never add requirements, documents, fees, dates or facts the student did not write. '
        'Never include a name or number; use [Your name] or [Your student ID] if needed.'
    )


def _model_input(message: str, presets: list[str], answers: list[tuple[str, str]]) -> str:
    parts = [f'Student message: {message or "(none)"}']
    if presets:
        parts.append('Suggested questions they picked: ' + ' | '.join(presets))
    for question, answer in answers:
        parts.append(f'Follow-up question: {question}\nTheir answer: {answer}')
    return '\n'.join(parts)


def _demo(message: str, presets: list[str], answers: list[tuple[str, str]],
          task_title: str) -> HandoffContent:
    """No model configured: the suggested questions, plus the message only when it's English."""
    english = bool(message) and message.isascii()
    if not presets and not english and not answers:
        return HandoffContent(status='ask', mode='demo', follow_up=[
            ('AI is off in this demo, so I can only use English. What would you like to ask '
            'the office?')])
    points = [*presets, *([message] if english else []),
              *(answer for _, answer in answers if answer.isascii())]
    if not points:
        points = ['[Your question in English]']
    return HandoffContent(status='ready', mode='demo', language='English',
                          topic_en=f'the step "{task_title}"', points_en=points,
                          points_back=points)


def draft_handoff(
    message: str,
    presets: list[str],
    answers: list[tuple[str, str]],
    *,
    task_title: str,
    office: str,
    client: OpenAI | None = None,
    model: str | None = None,
    timeout: float = 30,
) -> HandoffContent:
    """The English content for a handoff, or follow-up questions, or why it can't be made."""
    text = _all_text(message, presets, answers)
    mode = 'ai' if (client or os.getenv('OPENAI_API_KEY')) and (
        model or os.getenv('OPENAI_MODEL')) else 'demo'
    if any(r.search(text) for r in HIGH_RISK_REGEXES):
        # Never sent to the model: one fixed line asks for the DSO; the student explains there.
        return HandoffContent(status='ready', mode=mode, dso=True, language='English',
                              topic_en='a question about my immigration status',
                              points_en=[DSO_POINT], points_back=[DSO_POINT])
    if _has_name(text) or _has_numbers(text):
        return HandoffContent(status='rephrase', mode=mode, message=REPHRASE)
    if not text.strip():
        return HandoffContent(status='ask', mode=mode, follow_up=[
            'What would you like to ask the office? You can write in your own language.'])
    if mode == 'demo':
        return _demo(message, presets, answers, task_title)

    owned = None
    try:
        if client is None:
            client = owned = openai_client(os.environ['OPENAI_API_KEY'], timeout)
        response = client.responses.parse(
            model=model or os.environ['OPENAI_MODEL'],
            instructions=instructions(task_title, office, len(answers)),
            input=_model_input(message, presets, answers)[:4000],
            text_format=Draft,
            reasoning={'effort': 'none'},
            max_output_tokens=900,
            store=False,
        )
    except (OpenAIError, ValueError, KeyError):
        return HandoffContent(status='error', mode=mode,
                              message='Could not write the handoff right now. Try again.')
    finally:
        if owned is not None:
            owned.close()
    draft = response.output_parsed
    if draft is None:
        return HandoffContent(status='error', mode=mode,
                              message='Could not write the handoff right now. Try again.')
    if draft.follow_up and len(answers) < MAX_ROUNDS:
        return HandoffContent(status='ask', mode=mode, follow_up=draft.follow_up,
                              language=draft.language)
    points = [p for p in draft.points_en if p.strip()]
    # The model must not slip a name or number in; if it does, nothing is shown.
    if not points or _has_numbers(' '.join(points)):
        return HandoffContent(status='error', mode=mode,
                              message='Could not write the handoff right now. Try again.')
    back = draft.points_back if len(draft.points_back) == len(points) else points
    return HandoffContent(status='ready', mode=mode, language=draft.language,
                          topic_en=draft.topic_en, points_en=points, points_back=back)


# ---- Sample conversations: written in advance, so the page can show how the chat works
# without a model (no OpenAI key). They hold only a student's questions, never answers or
# requirements, so they can't put a wrong fact on screen. ----

def _sample(message, follow_up, answer, topic, points_en, points_back):
    return {'message': message, 'follow_up': follow_up, 'answer': answer,
            'result': {'status': 'ready', 'mode': 'sample', 'language': 'Chinese (Traditional)',
                       'topic_en': topic, 'points_en': points_en, 'points_back': points_back,
                       'dso': False, 'follow_up': [], 'message': None}}


SAMPLES = {
    'task_school_checkin': _sample(
        '我剛到美國，想去國際學生辦公室報到，要準備什麼？',
        '你想約什麼時候去報到？還有你有沒有已經收到的歡迎資料包（Welcome Packet）？',
        '這週四或週五都可以。歡迎資料包我有收到，但看不太懂報到的部分。',
        'my check-in as a new international student',
        [('I just arrived in the United States and I would like to check in with the '
         'International Student Advisor.'),
         'Could I come in this Thursday or Friday?',
         'Which documents should I bring to my check-in?',
         ('I received the Welcome Packet, but I did not fully understand the check-in part. '
         'Could you explain it to me?')],
        ['我剛到美國，想找國際學生顧問報到。', '我可以這週四或週五過去嗎？',
         '報到時我應該帶哪些文件？', '我有收到歡迎資料包，但不太懂報到的部分，可以跟我解釋嗎？']),
    'task_dmv_id': _sample(
        '我想辦 REAL ID，但是我沒有 SSN，可以辦嗎？',
        '你是要辦身分證（ID card），還是駕照？你已經在網路上預約了嗎？',
        '只要身分證。還沒預約。',
        'my first California REAL ID card',
        ['I would like to apply for my first California REAL ID card, not a driver\'s license.',
         'I do not have a Social Security number. Can I still apply?',
         'I have not made an appointment yet. How can I book one?'],
        ['我想申請第一張加州 REAL ID 身分證，不是駕照。', '我沒有社會安全號碼，還可以申請嗎？',
         '我還沒預約，要怎麼預約？']),
    'task_bank_account': _sample(
        '我想開銀行帳戶，但是沒有 SSN',
        '你想開哪一種帳戶？支票帳戶（checking）還是儲蓄帳戶（savings）？',
        '支票帳戶，最好不要月費',
        'opening a checking account as an international student',
        ['I would like to open a checking account.',
         'I do not have a Social Security number yet. Can I open an account without one?',
         'Do you have a student account with no monthly fee?'],
        ['我想開一個支票帳戶。', '我還沒有社會安全號碼，沒有的話可以開戶嗎？',
         '你們有沒有不收月費的學生帳戶？']),
    'task_ssn_application': _sample(
        '我找到了學校的工作，想申請 SSN',
        '你已經拿到學校國際學生辦公室（DSO）的信和雇主的信了嗎？',
        'DSO 的信拿到了，雇主的信還沒有',
        'my first Social Security number for my on-campus job',
        [('I have an on-campus job, and I would like to apply for my first Social Security '
         'number.'),
         ('I already have the letter from my DSO, but not the letter from my employer yet. '
         'Can I start my application now?'),
         'Do I need an appointment to bring my documents to the office?'],
        ['我有一份校內工作，想申請第一個社會安全號碼。',
         '我已經拿到 DSO 的信，但雇主的信還沒拿到。我現在可以先開始申請嗎？',
         '我帶文件去辦公室需要預約嗎？']),
}
GENERIC_SAMPLE = _sample(
    '我不太確定這一步要怎麼做，可以問誰？',
    '你想先問清楚哪一部分？例如要準備的文件、要不要預約，還是截止日期？',
    '要準備的文件，還有要不要預約',
    'this step',
    ['I am not sure how to complete this step.',
     'Which documents should I prepare?', 'Do I need to make an appointment?'],
    ['我不太確定要怎麼完成這一步。', '我應該準備哪些文件？', '我需要預約嗎？'])


def sample_for(task_id: str) -> dict:
    """The sample conversation for a task, or the generic one."""
    return SAMPLES.get(task_id, GENERIC_SAMPLE)


# ---- The scripts around the points: plain code, no model ----

def _numbered(points: list[str]) -> str:
    return '\n'.join(f'{i}. {p}' for i, p in enumerate(points, 1)) if len(points) > 1 \
        else points[0]


def spoken_script(content: dict, *, institution: str, greeting: str, in_person: bool,
                  school_office: bool) -> str:
    """What to read out on the phone or at the desk."""
    many = len(content['points_en']) > 1
    lines = [(f'{greeting}. My name is {NAME}, and I am a new F-1 international student at '
             f'{institution}.')]
    if school_office:
        lines.append(f'My student ID is {STUDENT_ID}.')
    lines.append(f"I'm {'here' if in_person else 'calling'} about {content['topic_en']}.")
    lines.append('I have a few questions:' if many else 'I have a question:')
    lines.append(_numbered(content['points_en']))
    lines.append('Thank you very much for your help.')
    return '\n'.join(lines)


def email_parts(content: dict, *, institution: str, office: str, school_office: bool,
                contact: str = '') -> tuple[str, str]:
    """(subject, body) to copy into an email; [placeholders] for the student to fill in."""
    topic = content['topic_en']
    subject = f'Question about {topic}' + (f' ({STUDENT_ID})' if school_office else '')
    who = (f'My name is {NAME}, and I am a new F-1 international student at {institution}'
           + (f' (student ID: {STUDENT_ID}).' if school_office else '.'))
    ask = ('I have a few questions:' if len(content['points_en']) > 1 else 'I have a question:')
    body = '\n\n'.join([
        f'Dear {office} team,',
        f'{who} I am writing about {topic}.',
        f"{ask}\n{_numbered(content['points_en'])}",
        'Thank you for your help. I look forward to your reply.',
        'Best regards,\n' + NAME + (f'\n{contact}' if contact else ''),
    ])
    return subject, body
