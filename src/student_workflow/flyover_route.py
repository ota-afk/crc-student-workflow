"""Your route page art: the 3D place icons, the spinning globe, the appointments card and the
world map that builds itself one eighth at a time as steps are finished.

The icons and maps are Blender renders of low-poly models (docs/credits.md), served from
app/static/flyover/route/. The globe and the shards are drawn by app/assets/flyover/route.js;
without it the page still works and every finished piece of the map is in colour.
"""

import html
import json
from datetime import date, time
from functools import lru_cache
from math import floor

from .flyover_appointments import clock
from .flyover_art import ASSETS, static_url
from .flyover_i18n import (
    _ES_SHORT,
    day_heading,
    lang,
    short_day,
    t,
    task_title,
    weekday,
)


def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def _month_short(day: date) -> str:
    """'AUG' / '8月' / 'AGO' above the day number in "Coming up"."""
    code = lang()
    if code == 'zh-Hant':
        return f'{day.month}月'
    if code == 'es':
        return _ES_SHORT[day.month - 1].upper()
    return f'{day:%b}'.upper()


ICON_CATEGORIES = ('school', 'immigration', 'dmv', 'bank', 'ssn_work')
MAP_PIECES = 8
# Each piece's left and right edge on the map image, in % of its width (the renders leave a
# small gap between pieces). Measured from the 1800 x 567 render.
MAP_CLIP = [(1.46, 13.12), (13.66, 25.32), (25.86, 37.52), (38.07, 49.73), (50.27, 61.93),
            (62.48, 74.14), (74.68, 86.34), (86.88, 98.54)]
# Sample routes drawn on the globe: big student cities into Sacramento.
HUB = (38.58, -121.49)
CITIES = [(35.68, 139.69), (37.57, 126.98), (10.82, 106.63), (19.08, 72.88), (6.52, 3.38),
          (-23.55, -46.63), (19.43, -99.13), (52.52, 13.4), (14.6, 120.98)]
# Dot colours in the appointments card (contrast checked against the day cell's white).
DOTS = {'appointment': '#777DA7', 'due': '#B8902F', 'closed': '#8A939C', 'conflict': '#C4402F'}
MARK_WORDS = {'appointment': 'Appointment', 'due': 'Due date', 'closed': 'Office closed',
              'conflict': 'Conflict'}


def icon_url(category: str | None) -> str | None:
    """The 3D icon for a task's place, or None when the task has no known category."""
    return static_url(f'flyover/route/{category}.webp') if category in ICON_CATEGORIES else None


def icon_img(category: str | None, css: str) -> str:
    """The icon as a decorative <img> (the category chip beside it says the same in words)."""
    url = icon_url(category)
    return f'<img class="{css}" src="{url}" alt="" aria-hidden="true">' if url else ''


def world_pieces(done: int, total: int) -> int:
    """How many of the map's eight pieces are built: a share of the steps finished."""
    if total <= 0 or done <= 0:
        return 0
    if done >= total:
        return MAP_PIECES
    return min(MAP_PIECES - 1, floor(MAP_PIECES * done / total))


@lru_cache(maxsize=1)
def route_script() -> str:
    return (ASSETS / 'route.js').read_text(encoding='utf-8')


@lru_cache(maxsize=1)
def _land() -> list:
    return json.loads((ASSETS / 'route-land.json').read_text(encoding='utf-8'))


def globe_html(reduce_motion: bool) -> str:
    """The low-poly globe with red flight paths into Sacramento, turning on its own."""
    config = json.dumps({'land': _land(), 'hub': HUB, 'cities': CITIES,
                         'label': t('Sacramento'), 'still': reduce_motion})
    label = t('A low-poly globe with red flight paths from around the world into Sacramento. '
              'Drag it, or use the arrow keys, to turn it.')
    return (f'<figure class="fly-globe-wrap"><canvas class="fly-globe" tabindex="0" role="img" '
            f'aria-label="{_esc(label)}" data-globe="{_esc(config)}" width="330" height="330"></canvas>'
            f'<figcaption><span class="fly-globe-key" aria-hidden="true"></span>'
            f'{_esc(t("Sample flight paths into Sacramento · drag to spin"))}</figcaption></figure>'
            f'<script>{route_script()}</script>')


def world_map_html(pieces: int, previous: int, reduce_motion: bool) -> str:
    """The gray world map with the built pieces in colour. route.js makes the newly built
    pieces fly in as shards when the map comes into view."""
    colour = static_url('flyover/route/map-colour.webp')
    slices = ''.join(
        f'<img class="fly-world-piece" data-piece="{index}" src="{colour}" alt="" aria-hidden="true" '
        f'style="clip-path:inset(0 {100 - right:.2f}% 0 {left:.2f}%)">'
        for index, (left, right) in enumerate(MAP_CLIP[:pieces]))
    alt = t('A low-poly world map in eight pieces. {built} of 8 are built in colour; the rest '
            'are gray.', built=pieces)
    return (f'<div class="fly-world" data-from="{min(previous, pieces)}" data-to="{pieces}" '
            f'data-still="{1 if reduce_motion else 0}" '
            f'data-shards="{static_url("flyover/route/map-shards.json")}">'
            f'<img class="fly-world-base" src="{static_url("flyover/route/map-gray.webp")}" '
            f'alt="{_esc(alt)}" width="1800" height="567">{slices}'
            '<canvas class="fly-world-shards" aria-hidden="true"></canvas></div>'
            f'<script>{route_script()}</script>')


# ---- The appointments card: what is booked, what is due, and what clashes ----

def _when(item: dict) -> time | None:
    return time.fromisoformat(item['time']) if item.get('time') else None


def conflicts(dated: dict[str, list[dict]], by_id: dict, offices: dict[str, str]) -> list[dict]:
    """Clashes in the student's own dates, each {'day', 'title', 'body', 'tasks'}:
    two visits on one day, a visit on a day its office is closed, a visit after its deadline."""
    found = []
    due_on = {item['task_id']: day for day, items in dated.items()
              for item in items if item['kind'] == 'due'}
    for day, items in sorted(dated.items()):
        visits = [item for item in items if item['kind'] == 'appointment']
        closed = [item for item in items if item['kind'] == 'closed']
        heading = day_heading(day)
        if len(visits) > 1:
            parts = [t('{title} at {time}', title=task_title(by_id[v['task_id']]), time=clock(_when(v)))
                     if _when(v) else task_title(by_id[v['task_id']]) for v in visits]
            found.append({'day': day, 'tasks': [v['task_id'] for v in visits],
                          'title': t('{day}: {count} visits on one day.', day=heading, count=len(visits)),
                          'body': t('{visits}. Leave time to get between offices, or move one.',
                                    visits='; '.join(parts))})
        for visit in visits:
            office = offices.get(visit.get('office_id') or '')
            if office and any(office in entry['offices'] for entry in closed):
                found.append({'day': day, 'tasks': [visit['task_id']],
                              'title': t('{day}: {office} is closed.', day=heading, office=office),
                              'body': t('“{title}” is booked on a day the office is closed. Pick '
                                        'another day.', title=task_title(by_id[visit['task_id']]))})
            due = due_on.get(visit['task_id'])
            if due and due < day:
                found.append({'day': day, 'tasks': [visit['task_id']],
                              'title': t('{day}: after the deadline.', day=heading),
                              'body': t('“{title}” is due {due}, but the visit is booked for {day}.',
                                        title=task_title(by_id[visit['task_id']]),
                                        due=short_day(due), day=short_day(day))})
    return found


def month_grid_html(year: int, month: int, dated: dict, clashes: list[dict], as_of: date,
                    weeks: list[list[date]]) -> str:
    """A small month: each day with up to three dots (appointment, due, closed, conflict)."""
    clash_days = {item['day'] for item in clashes}
    head = ''.join(f'<span>{_esc(weekday(day, short=True))}</span>' for day in weeks[0])
    cells = []
    for week in weeks:
        for day in week:
            if day.month != month:
                cells.append('<span class="blank"></span>')
                continue
            iso = day.isoformat()
            kinds = list(dict.fromkeys(item['kind'] for item in dated.get(iso, [])))
            if iso in clash_days:
                kinds.append('conflict')
            dots = ''.join(f'<i style="background:{DOTS[kind]}"></i>' for kind in kinds[:3])
            words = [t(MARK_WORDS[kind]) for kind in kinds]
            label = day_heading(day) + (': ' + ', '.join(words) if words else '')
            css = ' '.join(filter(None, ['today' if day == as_of else '',
                                         'busy' if kinds else '', 'clash' if iso in clash_days else '']))
            cells.append(f'<span class="day {css}" role="gridcell" aria-label="{_esc(label)}">'
                         f'{day.day}<b aria-hidden="true">{dots}</b></span>')
    legend = ''.join(f'<span><i style="background:{DOTS[kind]}"></i>{_esc(t(text))}</span>'
                     for kind, text in MARK_WORDS.items())
    return (f'<div class="fly-mini-cal"><div class="head" aria-hidden="true">{head}</div>'
            f'<div class="grid" role="grid">{"".join(cells)}</div>'
            f'<div class="legend">{legend}</div></div>')


def agenda_html(dated: dict, by_id: dict, offices: dict[str, str], clashes: list[dict],
                as_of: date, limit: int = 6) -> str:
    """"Coming up": the next appointments and due dates, each with its place's 3D icon."""
    clash_tasks = {(item['day'], task) for item in clashes for task in item['tasks']}
    rows = []
    for day in sorted(dated):
        if day < as_of.isoformat():
            continue
        for item in dated[day]:
            if item['kind'] == 'closed':
                continue
            task = by_id[item['task_id']]
            clash = (day, task['id']) in clash_tasks
            if item['kind'] == 'due':
                kind, css, place = t('Due date'), 'due', t('Task deadline')
            else:
                kind, css = t('Appointment'), 'appt'
                at = clock(_when(item)) if _when(item) else t('Time not set')
                office = offices.get(item.get('office_id') or '')
                place = f'{at} · {office}' if office else at
            if clash:
                kind, css = t('{kind} · conflict', kind=kind), css + ' clash'
            when = date.fromisoformat(day)
            rows.append(
                f'<li class="{css}"><div class="date"><small>{_esc(_month_short(when))}</small>'
                f'<b>{when.day}</b></div><div class="what"><span class="kind">{_esc(kind)}</span>'
                f'<b>{_esc(task_title(task))}</b><span class="place">{_esc(place)}</span></div>'
                f'{icon_img(task.get("category"), "icon")}</li>')
    if not rows:
        return f'<p class="fly-appts-empty">{_esc(t("Nothing booked or due yet."))}</p>'
    return f'<ol class="fly-agenda">{"".join(rows[:limit])}</ol>'


def conflicts_html(clashes: list[dict]) -> str:
    if not clashes:
        return f'<p class="fly-appts-empty">{_esc(t("Nothing overlaps."))}</p>'
    return ''.join(f'<div class="fly-clash" role="note"><b>{_esc(item["title"])}</b> '
                   f'{_esc(item["body"])}</div>' for item in clashes)
