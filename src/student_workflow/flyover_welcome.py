"""Flyover's welcome page: the hero, the landmark carousel and the information desk.

The art is pre-rendered from the Blender low-poly models (design/welcome-lowpoly in the
project files) and served as small WebP files from app/static/flyover/welcome. Motion is
CSS (fade-ins, the orbiting plane, the desk revealed on scroll) plus a few lines of script
for the carousel. Everything rests in place under "Reduce motion" or the system setting.
The sign-in card itself stays in flyover_signin.py.
"""

import html
import json
import math

from .flyover_art import static_url
from .flyover_i18n import t

# (file, landmark, place). The names stay in English in every language: they are proper names.
LANDMARKS = [
    ('golden-gate.webp', 'Golden Gate Bridge', 'San Francisco, United States'),
    ('eiffel.webp', 'Eiffel Tower', 'Paris, France'),
    ('tokyo-tower.webp', 'Tokyo Tower', 'Tokyo, Japan'),
    ('big-ben.webp', 'Big Ben', 'London, United Kingdom'),
    ('pyramids.webp', 'Pyramids of Giza', 'Giza, Egypt'),
]
WELCOME_ART = 'flyover/welcome/'
AUTOPLAY_MS = 4500  # one landmark every 4.5 s
HOLD_MS = 9000      # autoplay waits this long after the student moves the carousel
# The plane's orbit in the carousel's 520×500 box. The sprite sheet comes from
# design/welcome-lowpoly/plane.py: 72 frames, frame i at orbit angle 360·i/72, rendered from
# the landmarks' camera (pitch 22°), so the ellipse's height is r·sin(pitch).
ORBIT = {'sheet': 'plane-orbit.webp', 'frames': 72, 'cell': 84, 'pitch': 22,
         'cx': 260, 'cy': 250, 'r': 225, 'depth': .16, 'period': 16000, 'rest': 1.05}


def esc(value) -> str:
    return html.escape(str(value), quote=True)


def art_url(name: str) -> str:
    return static_url(WELCOME_ART + name)


def hero_copy_html() -> str:
    """The quote and the smaller line. Both fade in when the page loads (style.css)."""
    return (
        '<section class="fly-welcome-copy" aria-labelledby="fly-welcome-title">'
        f'<div class="fly-welcome-eyebrow fly-fade-1">'
        f'{esc(t("For international students at Cosumnes River College"))}</div>'
        f'<h1 id="fly-welcome-title" class="fly-welcome-quote fly-fade-2">'
        f'{esc(t("Flyover turns your arrival in the U.S. into one clear flight plan."))}</h1>'
        f'<p class="fly-welcome-sub fly-fade-3">'
        f'{esc(t("Visa status, Social Security, your ID and enrollment, in the right order."))} '
        f'<strong>{esc(t("Pursue your studies with certainty."))}</strong></p>'
        '</section>')


def rule_html() -> str:
    """The Linear-style separator between the hero and the sign-in section, full width."""
    return '<div class="fly-rule" role="separator"></div>'


def section_heading_html() -> str:
    """The "Select your language" heading under the rule."""
    return (f'<div id="fly-welcome-start" class="fly-welcome-step">{esc(t("Step 1"))}</div>'
            f'<h2 class="fly-welcome-h2">{esc(t("Select your language"))}</h2>')


def carousel_html(reduce_motion: bool = False) -> str:
    """Low-poly landmarks that rotate on their own, a range input as the horizontal scroll
    bar, and the plane orbiting above them. The script only moves the slides; without it the
    first landmark still shows."""
    count = len(LANDMARKS)
    slides = ''.join(
        f'<figure class="fly-lm" data-i="{index}" aria-hidden="{"false" if index == 0 else "true"}">'
        f'<img src="{art_url(name)}" alt="{esc(t("Low-poly model of {name}", name=title))}" '
        f'loading="{"eager" if index == 0 else "lazy"}"></figure>'
        for index, (name, title, _place) in enumerate(LANDMARKS))
    first = LANDMARKS[0]
    return f'''<div class="fly-carousel fly-fade-4{' fly-still' if reduce_motion else ''}"
  role="group" aria-roledescription="carousel" aria-label="{esc(t('Landmarks around the world'))}"
  data-autoplay="{0 if reduce_motion else AUTOPLAY_MS}" data-hold="{HOLD_MS}">
  {orbit_html(reduce_motion)}
  <div class="fly-lm-stage">{slides}</div>
  <div class="fly-lm-caption" aria-live="polite">
    <div class="fly-lm-name">{esc(first[1])}</div><div class="fly-lm-place">{esc(first[2])}</div></div>
  <div class="fly-lm-controls">
    <button type="button" class="fly-lm-prev" aria-label="{esc(t('Previous landmark'))}">‹</button>
    <label class="fly-lm-scroll"><span class="fly-sr">{esc(t('Choose a landmark'))}</span>
      <input class="fly-scroller" type="range" min="0" max="{count - 1}" step="1" value="0"></label>
    <button type="button" class="fly-lm-next" aria-label="{esc(t('Next landmark'))}">›</button>
    <span class="fly-lm-pos">1/{count}</span>
  </div>
  <script type="application/json" class="fly-lm-data">{_landmark_json()}</script>
</div>
<script>{CAROUSEL_JS}</script>'''


def _orbit_point(theta: float) -> tuple[float, float, float, int]:
    """(x, y, scale, frame) of the plane at orbit angle theta (radians; pi/2 = nearest)."""
    x = ORBIT['cx'] + ORBIT['r'] * math.cos(theta)
    y = ORBIT['cy'] + ORBIT['r'] * math.sin(math.radians(ORBIT['pitch'])) * math.sin(theta)
    scale = 1 + ORBIT['depth'] * math.sin(theta)
    frame = round(theta / (2 * math.pi) * ORBIT['frames']) % ORBIT['frames']
    return x, y, scale, frame


def orbit_html(reduce_motion: bool = False) -> str:
    """The 3D plane circling the landmark: a sprite sheet of Blender renders, one per 5° of
    the orbit, moved along the ellipse the orbit makes on screen. It passes behind the
    landmark on the far side and in front of it on the near side, and so does its path."""
    rx = ORBIT['r']
    ry = rx * math.sin(math.radians(ORBIT['pitch']))
    cx, cy, cell = ORBIT['cx'], ORBIT['cy'], ORBIT['cell']
    x, y, scale, frame = _orbit_point(ORBIT['rest'])
    sheet = art_url(ORBIT['sheet'])
    return (
        # The path as two halves of one dotted ellipse (st.html drops inline SVG): the far
        # half behind the landmark, the near half in front.
        ''.join(f'<div class="fly-orbit-ring fly-orbit-{half}" aria-hidden="true" '
                  f'style="left:{cx - rx}px;top:{cy - ry:.1f}px;width:{2 * rx}px;height:{2 * ry:.1f}px">'
                  '</div>' for half in ('back', 'front'))
        + f'<div class="fly-orbit-plane" aria-hidden="true" data-cx="{cx}" data-cy="{cy}" '
        f'data-rx="{rx}" data-ry="{ry:.2f}" data-depth="{ORBIT["depth"]}" '
        f'data-frames="{ORBIT["frames"]}" data-cell="{cell}" data-period="{ORBIT["period"]}" '
        f'data-rest="{ORBIT["rest"]}" data-still="{1 if reduce_motion else 0}" '
        f'style="width:{cell}px;height:{cell}px;'
        f'background-image:url({sheet});background-size:{cell * ORBIT["frames"]}px {cell}px;'
        f'background-position:-{frame * cell}px 0;'
        f'transform:translate({x - cell / 2:.1f}px,{y - cell / 2:.1f}px) scale({scale:.3f})"></div>')


def _landmark_json() -> str:
    data = [{'name': title, 'place': place} for _name, title, place in LANDMARKS]
    # '<' escaped so a name can never close the script tag (they are our own constants anyway).
    return json.dumps(data).replace('<', '\\u003c')


# Wires every carousel on the page once (st.html can run again on a rerun; the flag keeps it
# from adding a second timer). Slides sit side by side: the current one full size, its
# neighbours small and faded, the rest hidden, as in the Welcome artboard.
CAROUSEL_JS = '''
(function () {
  // The plane: angle from the clock, position on the ellipse, the sprite frame for that
  // angle, and in front of the landmark (z 3) on the near half, behind it (z 1) on the far.
  function orbit(el, still) {
    if (!el || still || el.dataset.still === '1') return;
    var d = el.dataset, cx = +d.cx, cy = +d.cy, rx = +d.rx, ry = +d.ry, depth = +d.depth;
    var frames = +d.frames, cell = +d.cell, period = +d.period, rest = +d.rest;
    var start = performance.now() - rest / (2 * Math.PI) * period;
    function tick(now) {
      if (!document.body.contains(el)) return;
      var th = ((now - start) % period) / period * 2 * Math.PI;
      var s = Math.sin(th), scale = 1 + depth * s;
      var x = cx + rx * Math.cos(th) - cell / 2, y = cy + ry * s - cell / 2;
      el.style.transform = 'translate(' + x.toFixed(1) + 'px,' + y.toFixed(1) + 'px) scale(' + scale.toFixed(3) + ')';
      el.style.backgroundPosition = -(Math.round(th / (2 * Math.PI) * frames) % frames) * cell + 'px 0';
      el.style.zIndex = s > 0 ? 3 : 1;
      requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  }
  document.querySelectorAll('.fly-carousel').forEach(function (root) {
    if (root.dataset.wired) return;
    root.dataset.wired = '1';
    var slides = Array.prototype.slice.call(root.querySelectorAll('.fly-lm'));
    var data = JSON.parse(root.querySelector('.fly-lm-data').textContent);
    var range = root.querySelector('.fly-scroller');
    var pos = root.querySelector('.fly-lm-pos');
    var name = root.querySelector('.fly-lm-name');
    var place = root.querySelector('.fly-lm-place');
    var n = slides.length, idx = 0, holdUntil = 0;
    var still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var every = still ? 0 : Number(root.dataset.autoplay);
    function show(i) {
      idx = (i + n) % n;
      slides.forEach(function (el, j) {
        var off = j - idx;
        if (off > n / 2) off -= n;
        if (off < -n / 2) off += n;
        var a = Math.abs(off);
        el.style.transform = 'translateX(' + (off * 190) + 'px) scale(' + (a ? .5 : 1) + ')';
        el.style.opacity = a === 0 ? 1 : a === 1 ? .38 : 0;
        el.style.zIndex = a ? 1 : 2;
        el.setAttribute('aria-hidden', a ? 'true' : 'false');
      });
      range.value = idx;
      pos.textContent = (idx + 1) + '/' + n;
      name.textContent = data[idx].name;
      place.textContent = data[idx].place;
    }
    function hold() { holdUntil = Date.now() + Number(root.dataset.hold); }
    root.querySelector('.fly-lm-prev').addEventListener('click', function () { hold(); show(idx - 1); });
    root.querySelector('.fly-lm-next').addEventListener('click', function () { hold(); show(idx + 1); });
    range.addEventListener('input', function () { hold(); show(Number(range.value)); });
    root.addEventListener('focusin', hold);
    show(0);
    orbit(root.querySelector('.fly-orbit-plane'), still);
    if (every > 0) {
      var timer = setInterval(function () {
        if (!document.body.contains(root)) { clearInterval(timer); return; }
        if (Date.now() > holdUntil && !document.hidden) show(idx + 1);
      }, every);
    }
  });
})();
'''


def desk_html() -> str:
    """The information desk with the receptionist. It fades in as it scrolls into view.

    The figure keeps the render's shape before the image loads, so it never collapses to
    nothing, and it is visible by default: only the script hides it, just before watching
    for it to come into view. No script, an old browser or Reduce motion: it simply shows.
    """
    return (
        f'<figure class="fly-desk" aria-label="{esc(t("Flyover welcome desk"))}">'
        f'<img src="{art_url("welcome-desk.webp")}" width="1200" height="936" decoding="async" alt="'
        f'{esc(t("A low-poly airport information desk: a welcome sign hangs above a curved desk, two flight screens on the wall, brochure stands on each side, and a receptionist waving hello"))}">'
        f'<div class="fly-desk-sign">{esc(t("WELCOME"))}</div>'
        '<div class="fly-desk-brand" aria-hidden="true">flyover</div>'
        f'<div class="fly-desk-hello">{esc(t("Hi! Let’s get you checked in."))}</div>'
        f'</figure><script>{DESK_JS}</script>')


DESK_JS = '''
(function () {
  var still = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    || document.querySelector('.fly-carousel.fly-still');
  document.querySelectorAll('.fly-desk').forEach(function (desk) {
    if (desk.dataset.wired) return;
    desk.dataset.wired = '1';
    if (still || !('IntersectionObserver' in window)) return;
    var box = desk.getBoundingClientRect();
    if (box.top < window.innerHeight) return;  // already on screen: no fade, just show it
    desk.classList.add('fly-desk-waiting');
    var seen = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (e.isIntersecting) { desk.classList.remove('fly-desk-waiting'); seen.disconnect(); }
      });
    }, { threshold: 0.15 });
    seen.observe(desk);
  });
})();
'''
