"""The Your route redesign: 3D place icons, the globe, the appointments card with conflicts,
the "Blocked:" note over Not yet, and the world map that builds one eighth per step."""

import json
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest
from test_flyover_app import APP, live, mark_done, signed_in_app  # noqa: F401  (live is a fixture)

from student_workflow import flyover_route as r
from student_workflow.flyover import _blocker
from student_workflow.flyover_tour import TOUR_STEPS

ROOT = Path(__file__).resolve().parents[1]


def page(app) -> str:
    return ' '.join(str(e.value) for e in app.get('html'))


@pytest.mark.parametrize('category', r.ICON_CATEGORIES)
def test_every_place_has_a_small_3d_icon(category):
    path = ROOT / r.icon_url(category)
    assert path.is_file() and path.read_bytes()[8:12] == b'WEBP'
    assert path.stat().st_size < 20_000


def test_unknown_places_get_no_icon():
    assert r.icon_url('moon') is None and r.icon_img(None, 'x') == ''


def test_the_map_art_and_shards_are_there():
    for name in ('map-gray.webp', 'map-colour.webp'):
        assert (ROOT / 'app/static/flyover/route' / name).read_bytes()[8:12] == b'WEBP'
    shards = json.loads((ROOT / 'app/static/flyover/route/map-shards.json').read_text())
    assert len(shards['pieces']) == r.MAP_PIECES == len(r.MAP_CLIP)
    for piece in shards['pieces']:
        assert piece and all(len(q) == 7 and 0 <= q[6] < len(shards['pal']) for q in piece)


@pytest.mark.parametrize(('done', 'total', 'pieces'), [
    (0, 8, 0), (1, 8, 1), (4, 8, 4), (7, 8, 7), (8, 8, 8),
    (1, 3, 2), (2, 3, 5), (3, 3, 8), (0, 0, 0), (5, 12, 3), (11, 12, 7)])
def test_the_world_builds_a_share_of_its_eight_pieces(done, total, pieces):
    assert r.world_pieces(done, total) == pieces


def test_the_map_shows_built_pieces_in_colour_and_says_how_many():
    html = r.world_map_html(3, 2, reduce_motion=False)
    assert html.count('class="fly-world-piece"') == 3
    assert 'data-from="2" data-to="3"' in html and 'data-still="0"' in html
    assert '3 of 8 are built in colour' in html
    assert 'data-from="0" data-to="0"' in r.world_map_html(0, 0, True)


@pytest.mark.skipif(shutil.which('node') is None, reason='Node is not installed')
def test_the_route_script_parses(tmp_path):
    script = tmp_path / 'route.js'
    script.write_text(r.route_script())
    result = subprocess.run(['node', '--check', str(script)], check=False, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_the_globe_has_a_label_and_its_data():
    html = r.globe_html(reduce_motion=True)
    assert 'role="img"' in html and 'Sacramento' in html and 'tabindex="0"' in html
    config = json.loads(re.search(r'data-globe="([^"]*)"', html).group(1).replace('&quot;', '"'))
    assert config['still'] is True and config['hub'] == list(r.HUB) and len(config['land']) > 10


def _task(task_id, title, category='dmv', due=None, offices=()):
    return {'id': task_id, 'title': title, 'category': category, 'status': 'Ready',
            'due': {'due_on': due} if due else {}, 'offices': list(offices)}


def test_conflicts_find_two_visits_a_closed_office_and_a_late_visit():
    by_id = {'a': _task('a', 'REAL ID card'), 'b': _task('b', 'Social Security number', 'ssn_work'),
             'c': _task('c', 'Pay fees', 'school', due='2026-08-20')}
    offices = {'dmv': 'California DMV', 'ssa': 'Social Security office'}
    dated = {
        '2026-08-25': [{'kind': 'appointment', 'task_id': 'a', 'time': '09:30', 'office_id': 'dmv'},
                       {'kind': 'appointment', 'task_id': 'b', 'time': '10:30', 'office_id': 'ssa'}],
        '2026-09-07': [{'kind': 'appointment', 'task_id': 'a', 'time': None, 'office_id': 'dmv'},
                       {'kind': 'closed', 'offices': ['California DMV'], 'notes': ['Labor Day']}],
        '2026-08-20': [{'kind': 'due', 'task_id': 'c'}],
        '2026-08-22': [{'kind': 'appointment', 'task_id': 'c', 'time': '13:00', 'office_id': None}],
    }
    found = r.conflicts(dated, by_id, offices)
    titles = [item['title'] for item in found]
    assert titles == ['Saturday, August 22: after the deadline.',
                      'Tuesday, August 25: 2 visits on one day.',
                      'Monday, September 7: California DMV is closed.']
    assert 'REAL ID card at 9:30 AM; Social Security number at 10:30 AM' in found[1]['body']
    # The calendar marks those days, and the agenda says which visits clash.
    weeks = __import__('calendar').Calendar(firstweekday=6).monthdatescalendar(2026, 8)
    grid = r.month_grid_html(2026, 8, dated, found, date(2026, 8, 14), weeks)
    assert grid.count('clash') == 2 and 'Tuesday, August 25: Appointment, Conflict' in grid
    agenda = r.agenda_html(dated, by_id, offices, found, date(2026, 8, 14))
    assert agenda.count('Appointment · conflict') == 4 and 'flyover/route/ssn_work.webp' in agenda
    assert 'Nothing overlaps.' in r.conflicts_html([])


def test_the_blocked_note_names_the_step_holding_the_most_back():
    tasks = [{'id': 'checkin', 'title': 'Report to school', 'status': 'Ready', 'priority': 'Required'},
             {'id': 'ssn', 'title': 'SSN', 'status': 'Blocked', 'priority': 'Recommended',
              'missing_prerequisites': ['checkin']},
             {'id': 'dmv', 'title': 'DMV', 'status': 'Blocked', 'priority': 'Optional',
              'missing_prerequisites': ['checkin']}]
    task, count = _blocker(tasks)
    assert task['id'] == 'checkin' and count == 2
    assert _blocker(tasks[:1]) is None


def test_the_route_page_has_the_new_parts(live):  # noqa: F811
    app = signed_in_app(APP)
    html = page(app)
    assert '<h1 class="fly-route-title">Your route</h1>' in html
    for part in ('fly-globe', 'fly-appts-head', 'fly-mini-cal', 'fly-world-base', 'fly-stop-icon',
                 'fly-gate-icon'):
        assert part in html, part
    assert '🏫' not in html and '🚗' not in html  # the places are 3D icons now
    assert 'Blocked:' in html and app.button(key='fly_blocker_go').label == 'Go to that step'
    assert '0 of 8 pieces built' in html


def test_go_to_that_step_opens_the_blocking_step(live):  # noqa: F811
    app = signed_in_app(APP)
    blocker, _ = _blocker(app.session_state['flyover_data']['workflow'])
    app.button(key='fly_blocker_go').click().run()
    assert not app.exception and app.session_state['flyover_detail'] == blocker['id']


def test_finishing_a_step_builds_a_piece_of_the_world(live):  # noqa: F811
    app = signed_in_app(APP)
    mark_done(app)
    assert not app.exception
    html = page(app)
    assert 'data-from="0" data-to="1"' in html and '1 of 8 pieces built' in html


def test_every_tour_target_is_on_the_route_page(live):  # noqa: F811
    html_keys = {e.key for e in _keyed(signed_in_app(APP))}
    for selector, *_ in TOUR_STEPS:
        key = selector.removeprefix('.st-key-')
        if key in ('flyover_ai', 'flyover_settings', 'flyover_profile_bar'):
            continue  # the header and profile bar, outside the route
        assert key in html_keys, key


def _keyed(app):
    """Every keyed element and container the page drew."""
    found, stack = [], [app._tree]
    while stack:
        node = stack.pop()
        if getattr(node, 'key', None):
            found.append(node)
        children = getattr(node, 'children', None) or {}
        stack.extend(children.values())
    return found
