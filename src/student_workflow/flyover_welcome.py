"""Flyover's welcome page: the hero, the landmark carousel and the information desk.

The art is pre-rendered from the Blender low-poly models (design/welcome-lowpoly in the
project files) and served as small WebP files from app/static/flyover/welcome. Motion is
CSS (fade-ins, the orbiting plane, the desk revealed on scroll) plus a few lines of script
for the carousel. Everything rests in place under "Reduce motion" or the system setting.
The sign-in card itself stays in flyover_signin.py.
"""

import html
import json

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
        f'<a class="fly-welcome-cta fly-fade-3" href="#fly-welcome-start">{esc(t("Get started"))}'
        '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.4"'
        ' aria-hidden="true"><path d="M12 5v14M6 13l6 6 6-6"/></svg></a>'
        '</section>')


def rule_html() -> str:
    """The Linear-style separator between the hero and the sign-in section, full width."""
    return '<div class="fly-rule" role="separator"></div>'


def section_heading_html() -> str:
    """The "Select your language" heading the "Get started" button jumps to."""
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
  <svg class="fly-orbit-path" aria-hidden="true" viewBox="0 0 520 130" preserveAspectRatio="none">
    <ellipse cx="260" cy="58" rx="200" ry="30" fill="none" stroke="#629677" stroke-opacity=".45"
      stroke-width="1.6" stroke-dasharray="2 7" stroke-linecap="round"/></svg>
  <img class="fly-orbit-plane" src="{art_url('plane.webp')}" alt="" aria-hidden="true">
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


def _landmark_json() -> str:
    data = [{'name': title, 'place': place} for _name, title, place in LANDMARKS]
    # '<' escaped so a name can never close the script tag (they are our own constants anyway).
    return json.dumps(data).replace('<', '\\u003c')


# Wires every carousel on the page once (st.html can run again on a rerun; the flag keeps it
# from adding a second timer). Slides sit side by side: the current one full size, its
# neighbours small and faded, the rest hidden, as in the Welcome artboard.
CAROUSEL_JS = '''
(function () {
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
    """The information desk with the receptionist. It fades in as it scrolls into view."""
    return (
        f'<figure class="fly-desk fly-reveal-on-scroll" aria-label="{esc(t("Flyover welcome desk"))}">'
        f'<img src="{art_url("welcome-desk.webp")}" loading="lazy" alt="'
        f'{esc(t("A low-poly airport information desk: a welcome sign hangs above a curved desk, two flight screens on the wall, brochure stands on each side, and a receptionist waving hello"))}">'
        f'<div class="fly-desk-sign">{esc(t("WELCOME"))}</div>'
        '<div class="fly-desk-brand" aria-hidden="true">flyover</div>'
        f'<div class="fly-desk-hello">{esc(t("Hi! Let’s get you checked in."))}</div>'
        '</figure>')
