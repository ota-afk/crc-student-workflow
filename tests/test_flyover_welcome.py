"""The welcome page: hero, landmark carousel, language dropdown, sign-in card, desk scene."""

import re

import pytest
from PIL import Image
from test_flyover_signin import first_screen, live  # noqa: F401  (live is a fixture)

from student_workflow.flyover_art import STATIC
from student_workflow.flyover_welcome import (
    LANDMARKS,
    carousel_html,
    desk_html,
    hero_copy_html,
)

ART = [name for name, _title, _place in LANDMARKS] + ['welcome-desk.webp', 'plane.webp']


@pytest.mark.parametrize('name', ART)
def test_each_welcome_render_is_a_small_static_webp(name):
    path = STATIC / 'flyover/welcome' / name
    assert path.is_file()
    with Image.open(path) as image:
        assert image.format == 'WEBP'
    assert path.stat().st_size < 120_000


def test_the_art_is_linked_not_embedded():
    page = hero_copy_html() + carousel_html() + desk_html()
    assert 'base64' not in page
    for url in re.findall(r'src="([^"]+)"', page):
        assert url.startswith('app/static/flyover/welcome/')
        assert (STATIC.parent / url.removeprefix('app/')).is_file()


def test_the_carousel_has_every_landmark_and_a_scroll_bar():
    html = carousel_html()
    assert html.count('class="fly-lm"') == len(LANDMARKS)
    assert f'max="{len(LANDMARKS) - 1}"' in html
    assert 'data-autoplay="4500"' in html


def test_reduce_motion_stops_the_carousel_autoplay():
    assert 'data-autoplay="0"' in carousel_html(reduce_motion=True)


def test_the_welcome_page_has_the_header_the_hero_and_the_sign_in_card(live):  # noqa: F811
    app = first_screen()
    assert not app.exception
    keys = {getattr(e, 'key', None) for e in app.get('button')}
    assert {'flyover_home', 'flyover_settings', 'flyover_try_demo'} <= keys
    page = ''.join(str(e.proto.body) for e in app.get('html'))
    assert 'Pursue your studies with certainty.' in page
    assert 'Select your language' in page


def test_the_language_dropdown_translates_the_welcome_page(live):  # noqa: F811
    app = first_screen()
    app.selectbox(key='flyover_lang_widget_welcome').select('es').run()
    assert app.session_state['flyover_lang'] == 'es'
    page = ''.join(str(e.proto.body) for e in app.get('html'))
    assert 'Elige tu idioma' in page
