"""W1 frontend performance: what each rerun sends, what is read from disk, what is cached."""

import mimetypes
import re
import tomllib
from pathlib import Path

import pytest
import requests
from PIL import Image
from streamlit.testing.v1 import AppTest
from test_streamlit import FakeResponse

from student_workflow import flyover_art
from student_workflow.flyover_art import (
    BANNERS,
    STATIC,
    banner,
    logo,
    static_url,
    stylesheet,
    svg_asset,
)
from student_workflow.flyover_signin import school_directory

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'app/flyover_app.py'
SCHOOLS = [{'school_id': 'crc', 'institution': 'Cosumnes River College',
            'city': 'Sacramento', 'state': 'CA', 'school_verified': False}]


# ---- Banners: small WebP files served by URL, not megabytes of base64 per rerun ----

def test_the_banner_links_to_static_files_instead_of_embedding_them():
    html = banner()
    assert 'base64' not in html
    assert re.findall(r'url\(([^)]+)\)', html) == [
        f'app/static/flyover/{name}' for name, _label in BANNERS]
    # The old banner was about 7 MB of image text; now it is a few hundred bytes.
    assert len(html) < 2_000


@pytest.mark.parametrize('name', [name for name, _label in BANNERS])
def test_each_banner_file_exists_and_is_a_small_webp(name):
    path = STATIC / 'flyover' / name
    assert path.is_file(), 'run scripts/build_webp.py'
    with Image.open(path) as image:
        assert image.format == 'WEBP'
        # Same size as its PNG master, so the hero still fills a 2x screen.
        with Image.open(flyover_art.ASSETS / name.replace('.webp', '.png')) as master:
            assert image.size == master.size
    assert path.stat().st_size < 300_000  # the PNGs were about 1.7 MB each


def test_static_serving_is_switched_on_for_the_banner_folder():
    config = tomllib.loads((ROOT / '.streamlit/config.toml').read_text(encoding='utf-8'))
    assert config['server']['enableStaticServing'] is True
    # Streamlit serves the `static` folder next to the app script it runs.
    assert STATIC == APP.parent / 'static'
    assert static_url('flyover/tokyo.webp') == 'app/static/flyover/tokyo.webp'


def test_webp_is_served_with_an_image_content_type():
    # Streamlit picks the Content-Type of a static file from mimetypes and sends nosniff;
    # some Pythons don't know .webp, and flyover_art registers it.
    from streamlit.web.server.component_file_utils import guess_content_type

    assert mimetypes.guess_type('banner.webp')[0] == 'image/webp'
    assert guess_content_type(str(STATIC / 'flyover/tokyo.webp')) == 'image/webp'


def test_the_logo_is_a_small_inline_webp():
    html = logo()
    assert 'data:image/webp;base64,' in html
    assert len(html) < 20_000  # was about 108 KB with the PNG


# ---- Committed CSS and SVG: read from disk once per process ----

@pytest.mark.parametrize('name', ['style.css', 'reduce-motion.css'])
def test_stylesheets_are_read_once_and_unchanged(monkeypatch, name):
    stylesheet.cache_clear()
    reads = []
    real_read_text = Path.read_text

    def counting_read_text(path, *args, **kwargs):
        reads.append(path.name)
        return real_read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'read_text', counting_read_text)
    first = stylesheet(name)
    second = stylesheet(name)
    assert reads == [name]  # the second call came from memory
    assert first == second == ('<style>' + real_read_text(flyover_art.ASSETS / name,
                                                          encoding='utf-8') + '</style>')


def test_svg_assets_are_cached():
    svg_asset.cache_clear()
    svg_asset('ai-help.svg')
    svg_asset('ai-help.svg')
    assert svg_asset.cache_info().hits == 1


def test_a_rerun_does_not_read_the_stylesheet_again(monkeypatch):
    def get(url, **kw):
        return FakeResponse(SCHOOLS)

    monkeypatch.setattr(requests, 'get', get)
    stylesheet.cache_clear()
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not app.exception
    misses = stylesheet.cache_info().misses
    app.run()  # a rerun, as any click causes
    assert stylesheet.cache_info().misses == misses


# ---- AI Help reruns on its own ----

def test_the_ai_help_chat_is_a_fragment():
    # AppTest reruns the whole script even for fragment widgets, so check the decorator.
    source = (ROOT / 'src/student_workflow/flyover.py').read_text(encoding='utf-8')
    assert re.search(r'@st\.fragment\ndef _chat\(', source)


# ---- GET /schools: fetched once and shared, but a failure is never kept ----

class SchoolsApi:
    def __init__(self, failures: int = 0):
        self.calls = 0
        self.failures = failures

    def get(self, url, **kw):
        if url.endswith('/health'):  # the app's wake-up check (#89); not a directory call
            return FakeResponse({'status': 'ok'})
        assert url.endswith('/schools')
        self.calls += 1
        if self.calls <= self.failures:
            raise requests.ConnectionError('school directory down (test)')
        return FakeResponse(SCHOOLS)


def test_the_school_directory_is_fetched_once(monkeypatch):
    api = SchoolsApi()
    monkeypatch.setattr(requests, 'get', api.get)
    assert school_directory('http://api.test') == SCHOOLS
    assert school_directory('http://api.test') == SCHOOLS
    assert api.calls == 1


def test_each_caller_gets_its_own_copy(monkeypatch):
    monkeypatch.setattr(requests, 'get', SchoolsApi().get)
    school_directory('http://api.test')[0]['institution'] = 'Changed by one page'
    assert school_directory('http://api.test')[0]['institution'] == 'Cosumnes River College'


def test_the_cache_is_per_api(monkeypatch):
    api = SchoolsApi()
    monkeypatch.setattr(requests, 'get', api.get)
    school_directory('http://one.test')
    school_directory('http://two.test')
    assert api.calls == 2


def test_a_failed_fetch_is_not_cached(monkeypatch):
    api = SchoolsApi(failures=1)
    monkeypatch.setattr(requests, 'get', api.get)
    with pytest.raises(requests.ConnectionError):
        school_directory('http://api.test')
    assert school_directory('http://api.test') == SCHOOLS
    assert api.calls == 2


def test_sign_in_retry_recovers_when_the_directory_comes_back(monkeypatch):
    api = SchoolsApi(failures=1)
    monkeypatch.setattr(requests, 'get', api.get)
    app = AppTest.from_file(str(APP), default_timeout=30).run()
    assert any('school list is unavailable' in error.value for error in app.error)
    app.button(key='flyover_signin_retry').click().run()
    assert not app.exception
    assert not app.error
    assert app.selectbox(key='flyover_signin_school').value == 'crc'


def test_a_second_visitor_reuses_the_directory(monkeypatch):
    api = SchoolsApi()
    monkeypatch.setattr(requests, 'get', api.get)
    for _visitor in range(2):  # two separate sessions
        app = AppTest.from_file(str(APP), default_timeout=30).run()
        assert app.selectbox(key='flyover_signin_school').value == 'crc'
    assert api.calls == 1
