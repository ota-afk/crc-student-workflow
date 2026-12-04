"""The site's language: every interface string and task we wrote has 繁體中文 and Español,
the placeholders match, and choosing a language changes the page (English stays the default)."""

import ast
import json
import re
from pathlib import Path

import pytest
from test_flyover_app import APP, live, signed_in_app  # noqa: F401  (live is a fixture)

from student_workflow import flyover_appointments as a
from student_workflow import flyover_checklist_page as c
from student_workflow import flyover_signin as s
from student_workflow import flyover_ui as u
from student_workflow import flyover_workflow as w
from student_workflow.flyover_i18n import LANGUAGES, table

SRC = Path(__file__).resolve().parents[1] / 'src/student_workflow'
FILES = ['flyover.py', 'flyover_signin.py', 'flyover_state.py', 'flyover_appointments.py',
         'flyover_scenario.py', 'flyover_i18n.py', 'flyover_welcome.py', 'flyover_ui.py',
         'flyover_workflow.py', 'flyover_checklist_page.py', 'flyover_profile.py',
         'flyover_handoff.py']
CODES = [code for code in LANGUAGES if code != 'en']


def used_keys() -> set[str]:
    """t('literal') calls, plus the constants the page translates through a variable."""
    keys = set()
    for name in FILES:
        for node in ast.walk(ast.parse((SRC / name).read_text(encoding='utf-8'))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == 't' and node.args
                    and isinstance(node.args[0], ast.Constant)):
                keys.add(node.args[0].value)
    keys |= set(u.STATUS_LABELS.values()) | {label for _, label in u.CATEGORIES.values()}
    keys |= {text for group in u.ROUTE_GROUPS for text in group[1:] if text}
    keys |= {heading for _, heading, _ in c.STEP_GROUPS} | {text for _, text in c.CAL_LEGEND}
    keys |= {text for _, text in c.BAR_LEGEND}
    keys |= set(w.ROUTE_VIEWS.values()) | {text for _, text in w.ROUTE_LEGEND}
    keys |= {label for label, _ in c.VISIT_FACTS} | set(u.DUE_NEEDS.values())
    keys |= set(s.ENROLLMENT_TERMS.values()) | set(s.ENROLLMENT_PRIORITIES.values())
    keys |= set(s.STUDENT_TYPES.values()) | set(s.DMV_GOALS.values())
    keys |= {u.SAVE_FAILED, w.SKIP_HELP, s.F1_ONLY, a.HOURS_NOT_CONFIRMED}
    keys |= set(a.OTHER_SERVICE.values()) | {'Required', 'Recommended', 'Optional', 'Closed'}
    return keys


@pytest.mark.parametrize('code', CODES)
def test_every_interface_string_is_translated(code):
    missing = sorted(used_keys() - set(table(code)['ui']))
    assert not missing, missing


@pytest.mark.parametrize('code', CODES)
def test_translations_keep_the_placeholders(code):
    fields = lambda text: sorted(set(re.findall(r'\{(\w+)\}', text)))
    wrong = [key for key, value in table(code)['ui'].items() if fields(key) != fields(value)]
    assert not wrong, wrong


@pytest.mark.parametrize('code', CODES)
def test_every_task_title_and_step_we_wrote_is_translated(code):
    rules = json.loads((SRC.parents[1] / 'data/rules/rules.json').read_text(encoding='utf-8'))
    tasks = table(code)['tasks']
    for task in rules['tasks']:
        assert tasks[task['id']]['title'], task['id']
        assert set(tasks[task['id']]['steps']) == {step['id'] for step in task.get('steps', [])}


def test_english_is_the_default_and_the_header_offers_three_languages(live):  # noqa: F811
    app = signed_in_app(APP)
    assert app.session_state['flyover_lang'] == 'en'
    picker = next(g for g in app.get('button_group') if g.key == 'flyover_lang_widget_header')
    assert picker.options == ['English', '繁體中文', 'Español']
    assert not any('Translated by AI' in c for c in (e.value for e in app.caption))


def test_choosing_chinese_translates_the_route_and_says_so(live):  # noqa: F811
    app = signed_in_app(APP)
    app.button_group(key='flyover_lang_widget_header').set_value('zh-Hant').run()
    assert not app.exception
    assert app.query_params.get('lang') == 'zh-Hant'  # a reload keeps the choice
    html = ' '.join(str(e.value) for e in app.get('html'))
    assert '你的路線' in [e.value for e in app.subheader]
    assert '繳交 CRC 學費和雜費' in html and '今天到期' in html  # a task title and a due badge
    assert any('由 AI 翻譯' in str(e.value) for e in app.caption)
    assert app.button(key='flyover_status:done').label == '標記為完成'


def test_spanish_from_the_address_is_kept(live):  # noqa: F811
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_file(APP, default_timeout=30)
    app.query_params['lang'] = 'es'
    app.run()
    assert app.session_state['flyover_lang'] == 'es'
    assert any(b.label == 'Probar la demo de CRC' for b in app.button)


@pytest.mark.parametrize('code', CODES)
def test_every_page_draws_in_each_language(live, code):  # noqa: F811
    from test_flyover_app import edit_profile, open_checklist
    from test_flyover_live_api import open_profile
    app = signed_in_app(APP)
    app.button_group(key='flyover_lang_widget_header').set_value(code).run()
    for task in app.session_state['flyover_data']['workflow']:
        app = open_checklist(app, task['id'])  # each task's page, calendar and steps
        assert not app.exception, task['id']
    app.button(key='fly_cl_back').click().run()
    open_profile(app)
    assert not app.exception
    app.button(key='flyover_profile_back').click().run()
    edit_profile(app)  # Profile setup, in this language (AppTest can't submit translated
    assert not app.exception  # radio labels, so step two is checked in English elsewhere)
    assert app.subheader[0].value == table(code)['ui']['Profile setup']
