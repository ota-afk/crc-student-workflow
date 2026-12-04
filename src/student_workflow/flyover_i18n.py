"""The site's language: English (the default), 繁體中文 or Español, chosen by the student.

t('English text', name=value) gives the text in the chosen language. The English text is the
key, so a string with no translation yet simply stays English. Translations live in
i18n/<code>.json: "ui" for the interface, "tasks" for the task titles and small steps we
wrote ourselves (by task id and step id).

Never translated: the official rule text from our sources (rule statements, evidence, notes,
document names from a rule) and anything a student typed. Readers act on those, and the
English source is the authority; a translated page says so (translation_note).
"""

import json
from datetime import date
from functools import cache
from pathlib import Path

import streamlit as st

LANGUAGES = {'en': 'English', 'zh-Hant': '繁體中文', 'es': 'Español'}
LANG_KEY = 'flyover_lang'
WIDGET_KEY = 'flyover_lang_widget'
FOLDER = Path(__file__).parent / 'i18n'


@cache
def table(code: str) -> dict:
    """{'ui': {...}, 'tasks': {...}} for a language; English has none (it is the key)."""
    if code == 'en':
        return {'ui': {}, 'tasks': {}}
    return json.loads((FOLDER / f'{code}.json').read_text(encoding='utf-8'))


def lang() -> str:
    """The chosen language: this session's choice, else ?lang= in the address, else English."""
    code = st.session_state.get(LANG_KEY)
    if code not in LANGUAGES:
        asked = st.query_params.get('lang')
        code = asked if asked in LANGUAGES else 'en'
        st.session_state[LANG_KEY] = code
    return code


def t(text: str, **values) -> str:
    """The text in the chosen language, with {name} filled in from values."""
    code = lang()
    if code != 'en':
        text = table(code)['ui'].get(text, text)
    return text.format(**values) if values else text


def task_title(task: dict) -> str:
    entry = table(lang())['tasks'].get(task.get('id'), {})
    return entry.get('title') or task.get('title', '')


def step_text(task_id: str, step: dict) -> str:
    entry = table(lang())['tasks'].get(task_id, {})
    return (entry.get('steps') or {}).get(step.get('id'), step.get('text', ''))


def set_lang(code: str) -> None:
    """Keep the choice for this session and in the address, so a reload keeps it too."""
    if code not in LANGUAGES:
        return
    st.session_state[LANG_KEY] = code
    if code == 'en':
        st.query_params.pop('lang', None)
    else:
        st.query_params['lang'] = code


def language_picker(key_suffix: str = '') -> None:
    """The language choice (a segmented control), in each language's own name."""
    widget = WIDGET_KEY + key_suffix
    st.session_state[widget] = lang()
    st.segmented_control('🌐 Language', list(LANGUAGES), format_func=LANGUAGES.get,
                         key=widget, on_change=lambda: set_lang(st.session_state[widget]),
                         label_visibility='collapsed', selection_mode='single')


def language_select(key_suffix: str = '') -> None:
    """The same choice as a dropdown, for the welcome page's "Select your language"."""
    widget = WIDGET_KEY + key_suffix
    st.session_state[widget] = lang()
    st.selectbox(t('Language'), list(LANGUAGES), format_func=LANGUAGES.get, key=widget,
                 on_change=lambda: set_lang(st.session_state[widget]))


def translation_note() -> str:
    """One line on a translated page; '' in English."""
    return '' if lang() == 'en' else t('Translated by AI. The English version is the official '
                                       'one, and official rule text stays in English.')


# ---- Dates, written the way each language writes them ----
_ES_MONTHS = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto',
              'septiembre', 'octubre', 'noviembre', 'diciembre']
_ES_SHORT = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sept', 'oct', 'nov', 'dic']
_WEEKDAYS = {'zh-Hant': ['星期一', '星期二', '星期三', '星期四', '星期五', '星期六', '星期日'],
             'es': ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo']}
_WEEKDAYS_SHORT = {'zh-Hant': ['一', '二', '三', '四', '五', '六', '日'],
                   'es': ['lun', 'mar', 'mié', 'jue', 'vie', 'sáb', 'dom']}


def _day(value) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def short_day(value) -> str:
    """'Aug 14' / '8月14日' / '14 ago'."""
    day, code = _day(value), lang()
    if code == 'zh-Hant':
        return f'{day.month}月{day.day}日'
    if code == 'es':
        return f'{day.day} {_ES_SHORT[day.month - 1]}'
    return f'{day:%b} {day.day}'


def long_day(value, padded: bool = False) -> str:
    """'August 14, 2026' / '2026年8月14日' / '14 de agosto de 2026' (padded: 'August 04, 2026')."""
    day, code = _day(value), lang()
    if code == 'zh-Hant':
        return f'{day.year}年{day.month}月{day.day}日'
    if code == 'es':
        return f'{day.day} de {_ES_MONTHS[day.month - 1]} de {day.year}'
    return f'{day:%B %d, %Y}' if padded else f'{day:%B} {day.day}, {day.year}'


def medium_day(value) -> str:
    """'Aug 04, 2026' / '2026年8月4日' / '4 ago 2026'."""
    day, code = _day(value), lang()
    if code == 'zh-Hant':
        return f'{day.year}年{day.month}月{day.day}日'
    if code == 'es':
        return f'{day.day} {_ES_SHORT[day.month - 1]} {day.year}'
    return f'{day:%b %d, %Y}'


def dated_line(value) -> str:
    """'Fri, Aug 14, 2026' / '2026年8月14日（星期五）' / 'vie, 14 ago 2026'."""
    day, code = _day(value), lang()
    if code == 'zh-Hant':
        return f'{day.year}年{day.month}月{day.day}日（{weekday(day)}）'
    if code == 'es':
        return f'{weekday(day, short=True)}, {day.day} {_ES_SHORT[day.month - 1]} {day.year}'
    return f'{day:%a, %b} {day.day}, {day.year}'


def day_heading(value) -> str:
    """'Friday, August 14' / '8月14日 星期五' / 'viernes, 14 de agosto'."""
    day, code = _day(value), lang()
    if code == 'zh-Hant':
        return f'{day.month}月{day.day}日 {weekday(day)}'
    if code == 'es':
        return f'{weekday(day)}, {day.day} de {_ES_MONTHS[day.month - 1]}'
    return f'{day:%A}, {day:%B} {day.day}'


def weekday(value, short: bool = False) -> str:
    """'Friday' / '星期五' / 'viernes' (short: 'Fri' / '五' / 'vie')."""
    day, code = _day(value), lang()
    if code == 'en':
        return f'{day:%a}' if short else f'{day:%A}'
    return (_WEEKDAYS_SHORT if short else _WEEKDAYS)[code][day.weekday()]


def month_year(month: int, year: int) -> str:
    """'August 2026' / '2026年8月' / 'agosto de 2026'."""
    code = lang()
    if code == 'zh-Hant':
        return f'{year}年{month}月'
    if code == 'es':
        return f'{_ES_MONTHS[month - 1]} de {year}'
    return f'{date(year, month, 1):%B} {year}'
