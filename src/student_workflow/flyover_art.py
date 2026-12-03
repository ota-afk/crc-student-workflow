"""Local artwork and decorative flight-map markup. No student data is cached."""

import base64
import json
import math
import mimetypes
from functools import lru_cache
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[2] / 'app/assets/flyover'
# Files Streamlit serves as-is (server.enableStaticServing in .streamlit/config.toml): the
# `static` folder next to the app script, at the URL path app/static/. Relative URLs, so the
# app also works behind a path prefix.
STATIC = Path(__file__).resolve().parents[2] / 'app/static'
STATIC_URL = 'app/static/'
BANNERS = [('tokyo.webp', 'Shibuya, Tokyo'), ('san-francisco.webp', 'San Francisco Bay'),
           ('las-vegas.webp', 'Las Vegas, Nevada')]

# Python only learned .webp in 3.13 on some systems. Streamlit picks a static file's
# Content-Type from this table and sends nosniff, so register it rather than serve the
# banners as application/octet-stream.
mimetypes.add_type('image/webp', '.webp')


@lru_cache(maxsize=6)
def asset_data(name: str) -> str:
    mime = mimetypes.guess_type(name)[0] or 'application/octet-stream'
    return f'data:{mime};base64,' + base64.b64encode((ASSETS / name).read_bytes()).decode()


def static_url(path: str) -> str:
    """The browser URL of a file under app/static (tests check that each one exists)."""
    return STATIC_URL + path


@lru_cache(maxsize=4)
def stylesheet(name: str) -> str:
    """A committed stylesheet from app/assets/flyover, read from disk once per process."""
    return '<style>' + (ASSETS / name).read_text(encoding='utf-8') + '</style>'


@lru_cache(maxsize=4)
def svg_asset(name: str) -> str:
    """A committed SVG from app/assets/flyover as a data URI (our own files, never user input)."""
    return 'data:image/svg+xml;base64,' + base64.b64encode((ASSETS / name).read_bytes()).decode()


@lru_cache(maxsize=1)
def logo() -> str:
    # logo-header.webp is logo-peach.png at 420px wide (sharp at the header's 190px on a 2x
    # screen), saved as WebP by scripts/build_webp.py: about 10 KB instead of 2.4 MB. It stays
    # inline because an SVG shown as an image can't load other files, and it is resent on
    # every full rerun (each status change), so it has to be small.
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1888 832" role="img" '
            'aria-label="Flyover"><rect width="1888" height="832" fill="#E6CCBE"/>'
            f'<image href="{asset_data("logo-header.webp")}" width="1888" height="832"/></svg>')


@lru_cache(maxsize=1)
def banner() -> str:
    # The banners are URLs to cached static files, not base64 data: the page used to resend
    # about 7 MB of image text on every rerun of the first page.
    return '<div class="flyover-slides" aria-hidden="true">' + ''.join(
        f'<div class="flyover-slide slide-{index}" '
        f'style="background-image:url({static_url("flyover/" + name)})">'
        f'<span>{label}</span></div>' for index, (name, label) in enumerate(BANNERS)
    ) + '</div>'


def flight_map(pieces: float, animate: bool = True, previous: float = 0) -> str:
    land = '''<path d="M60 70L105 36 184 26 230 43 270 35 302 65 267 86 242 92 220 121
      180 113 158 145 122 126 102 99 64 97Z M190 153L230 152 254 185 250 208 223 251
      207 237 198 203 180 177Z M370 32L415 19 442 38 418 68 386 66Z
      M500 81L527 48 566 45 595 70 614 82 594 102 557 104 540 124 510 115Z
      M534 127L572 116 607 141 619 171 598 203 571 230 550 219 535 184 510 158Z
      M601 58L665 36 726 40 773 24 850 42 898 53 950 44 1022 66 1061 88 1025 114
      985 113 945 136 917 116 883 149 851 136 832 163 813 144 780 139 755 107
      718 113 688 97 657 107 622 92Z M737 126L765 134 778 160 759 181 747 165Z
      M851 171L872 182 881 204 861 199Z M887 211L937 189 988 196 1005 229
      971 250 918 244 892 232Z M1032 230L1048 243 1040 256 1022 252Z"/>
      <path d="M206 100 Q470 0 820 105 Q970 150 956 223" fill="none" stroke="#777DA7"
        stroke-width="2.5" stroke-dasharray="7 9"/>
      <circle cx="206" cy="100" r="7"/><circle cx="820" cy="105" r="7"/>
      <circle cx="956" cy="223" r="7"/>'''
    clips = [
        'M0 0H400V95C430 75 442 105 426 117C415 126 405 121 400 119V280H0Z',
        'M400 0H800V174C830 154 841 185 826 197C815 206 805 201 800 199V280H400V119C405 121 415 126 426 117C442 105 430 75 400 95Z',
        'M800 0H1200V280H800V199C805 201 815 206 826 197C841 185 830 154 800 174Z',
    ]
    groups = []
    for index in range(3):
        fraction = max(0, min(1, pieces - index))
        before = max(0, min(1, previous - index))
        # Clip the visible portion within each interlocking puzzle silhouette.
        right = 100 - ((index * 400 + fraction * 440) / 1200 * 100)
        old_right = 100 - ((index * 400 + before * 440) / 1200 * 100)
        moving = animate and fraction > before
        shape = f'<path d="{clips[index]}" fill="#E5EDDF" stroke="#629677" stroke-width="2"/>{land}'
        groups.append(f'<g clip-path="url(#piece-{index})" opacity=".10">{shape}</g>')
        if fraction:
            groups.append(f'<g clip-path="url(#piece-{index})"><g class="reveal-{index}" '
                          f'style="clip-path:inset(0 {right}% 0 0);opacity:.68;'
                          f'animation:{"reveal" + str(index) + " .9s ease-out both" if moving else "none"}">{shape}</g></g>')
        groups.append(f'<style>@keyframes reveal{index}{{from{{clip-path:inset(0 {old_right}% 0 0)}}'
                      f'to{{clip-path:inset(0 {right}% 0 0)}}}}</style>')
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 280" fill="#629677">
      <style>@media(prefers-reduced-motion:reduce){{g{{animation:none!important}}}}</style>
      <defs>{"".join(f'<clipPath id="piece-{i}"><path d="{path}"/></clipPath>' for i, path in enumerate(clips))}</defs>
      {"".join(groups)}</svg>'''
    encoded = base64.b64encode(svg.encode()).decode()
    return f'<div class="flight-map" style="background-image:url(data:image/svg+xml;base64,{encoded})" aria-hidden="true"></div>'


# ---- Low-poly airplane for the scroll-over scene (flat facets, Flyover palette) ----

_INK = '#28323C'
_SAGE = '#629677'


def _mix(a: str, b: str, t: float) -> str:
    one = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    two = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return '#' + ''.join(f'{round(x + (y - x) * t):02X}' for x, y in zip(one, two, strict=True))


def _poly(points, fill: str) -> str:
    return '<polygon points="' + ' '.join(f'{x:.1f},{y:.1f}' for x, y in points) + f'" fill="{fill}"/>'


def _ring(cx: float, cy: float, r: float, n: int, rot: float = 0) -> list[tuple[float, float]]:
    return [(cx + r * math.sin(math.radians(rot + 360 * k / n)),
             cy - r * math.cos(math.radians(rot + 360 * k / n))) for k in range(n + 1)]


def _nearest(table, angle: float) -> str:
    return min(table, key=lambda item: abs(((angle - item[0] + 180) % 360) - 180))[1]


_BODY = [(15, '#F6F5FB'), (45, '#E8E9F3'), (75, '#D5D8EA'), (105, '#C2C6E0'), (135, '#6FA283'),
         (165, '#5C9070'), (195, '#4F8062'), (225, '#5E9172'), (255, '#CBCEE4'), (285, '#DEE0EF'),
         (315, '#EDEEF7'), (345, '#FBFBFE')]
_NACELLE = [(18, '#F4F4FA'), (54, '#E4E6F2'), (90, '#CBCEE4'), (126, '#B3B8D6'), (162, '#A2A8CB'),
            (198, '#9AA0C5'), (234, '#B8BDD9'), (270, '#D2D5E8'), (306, '#E6E8F3'), (342, '#F7F7FC')]


def _facets(cx, cy, r, n, colour, rot=0) -> str:
    v = _ring(cx, cy, r, n, rot)
    return ''.join(_poly([(cx, cy), v[k], v[k + 1]], colour((rot + 360 * (k + .5) / n) % 360))
                   for k in range(n))


def _wing(shade: float) -> str:
    def s(colour: str) -> str:
        return _mix(colour, _INK, shade)
    return (_poly([(230, 252), (50, 226), (46, 240), (230, 282)], s('#DADCEC'))
            + _poly([(230, 252), (50, 226), (62, 232), (230, 264)], s('#F0F0F8'))
            + _poly([(230, 282), (46, 240), (52, 246), (230, 290)], s('#A9AECB'))
            + _poly([(50, 226), (40, 198), (60, 224)], s('#8A90B8')))


def _engine(cx: float, cy: float, shade: float) -> str:
    def s(colour: str) -> str:
        return _mix(colour, _INK, shade)
    out = _poly([(cx - 8, cy - 40), (cx + 8, cy - 40), (cx + 12, cy - 22), (cx - 12, cy - 22)], s('#C6CAE0'))
    out += _facets(cx, cy, 42, 10, lambda a: s(_nearest(_NACELLE, a)))
    out += _poly(_ring(cx, cy, 34, 10)[:-1], s(_SAGE)) + _poly(_ring(cx, cy, 29, 10)[:-1], _INK)
    blades = _ring(cx, cy, 29, 10)
    out += ''.join(_poly([(cx, cy), blades[k], blades[k + 1]], '#3B4856' if k % 2 else '#222B34')
                   for k in range(10))
    return out + _poly(_ring(cx, cy, 7, 6)[:-1], '#D7D9EA')


@lru_cache(maxsize=1)
def plane_svg() -> str:
    """A front-on jet; its windshield sits at 37.6% of the height, the zoom's anchor."""
    parts = [
        _poly([(291, 58), (309, 58), (314, 142), (286, 142)], '#C9CCE3'),
        _poly([(291, 58), (300, 58), (300, 142), (286, 142)], '#E6E7F2'),
        _poly([(291, 58), (309, 58), (310, 74), (290, 74)], _SAGE),
        f'<g>{_wing(0)}</g>', f'<g transform="translate(600,0) scale(-1,1)">{_wing(.12)}</g>',
        _engine(158, 276, 0), _engine(442, 276, .1),
        _facets(300, 215, 80, 12, lambda a: _nearest(_BODY, a)),
        _facets(300, 226, 38, 6, lambda a: _mix(_nearest(_BODY, a), '#FFFFFF', .35), rot=30),
        _poly([(258, 152), (342, 152), (334, 184), (266, 184)], _INK),
        _poly([(262, 156), (286, 156), (270, 178)], '#5B6B7C'),
        _poly([(298, 156), (318, 156), (306, 178)], '#3B4856'),
        _poly([(298, 152), (302, 152), (302, 184), (298, 184)], '#E8E9F3'),
    ]
    for x in (262, 338):
        parts += [f'<rect x="{x - 2.5}" y="285" width="5" height="48" fill="{_INK}"/>',
                  f'<rect x="{x - 12}" y="326" width="9" height="26" rx="3" fill="{_INK}"/>',
                  f'<rect x="{x + 3}" y="326" width="9" height="26" rx="3" fill="{_INK}"/>']
    parts += [f'<rect x="297.5" y="296" width="5" height="40" fill="{_INK}"/>',
              f'<rect x="289" y="330" width="9" height="22" rx="3" fill="{_INK}"/>',
              f'<rect x="302" y="330" width="9" height="22" rx="3" fill="{_INK}"/>']
    return ('<svg viewBox="0 40 600 340" xmlns="http://www.w3.org/2000/svg">'
            + ''.join(parts) + '</svg>')


_CLOUD = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 80">'
          '<polygon points="8,72 10,52 40,42 60,22 92,14 120,26 142,18 170,32 192,52 194,72" fill="#fff"/>'
          '<polygon points="8,72 10,60 194,60 194,72" fill="#E4E5F1"/></svg>')


def _svg_src(svg: str) -> str:
    # st.html strips inline <svg>, so the art travels as an image data URL.
    return 'data:image/svg+xml;base64,' + base64.b64encode(svg.encode()).decode()


def flight_scene(static: bool) -> str:
    """Scroll-over scene. CSS scroll timelines drive it; no script is needed."""
    cloud = _svg_src(_CLOUD)
    clouds = ''.join(f'<img class="fly-cloud fly-cloud-{n}" src="{cloud}" alt="">' for n in range(5))
    return (
        f'<div class="fly-runway{" is-static" if static else ""}"><div class="fly-stage">'
        f'<div class="fly-sky">{clouds}'
        '<p class="fly-msg">You’re ready to go. <span>Let’s get your professional up to speed.</span></p>'
        f'<div class="fly-plane"><div class="fly-plane-inner"><img src="{_svg_src(plane_svg())}" '
        'alt="A low-poly airplane flying toward you"></div></div>'
        '<div class="fly-hint">Scroll to fly</div></div>'
        '<div class="fly-reveal"><div class="fly-reveal-inner" id="airshow">'
        '<h2>Meet <span>Airshow</span>, your AI assistant.</h2>'
        '<p>Tell Airshow what you want to get done and who you’re seeing. It drafts a handoff '
        'you can share and the questions worth asking.</p></div></div>'
        '</div></div>'
    )


# ---- Low-poly art for the View Checklist page (STU-D08-FE) ----
# Modelled and rendered in Blender (team folder: output/flyover-lowpoly, build_lowpoly.py).

@lru_cache(maxsize=8)
def webp_asset(name: str) -> str:
    """A committed WebP from app/assets/flyover as a data URI (a few KB each)."""
    return 'data:image/webp;base64,' + base64.b64encode((ASSETS / name).read_bytes()).decode()


def lowpoly_img(name: str, css_class: str) -> str:
    """Decorative art: hidden from screen readers, never the only carrier of meaning."""
    return f'<img class="{css_class}" src="{webp_asset(name)}" alt="" aria-hidden="true">'


# Where each footer cloud floats: mesh, x (fraction of width), base (px above the bottom),
# size (px per unit) and depth (0 far .. 1 near; near clouds are bolder and drift faster).
CLOUD_FLOCK = [
    {'m': 2, 'x': -.02, 'b': 30, 's': 40, 'd': .55}, {'m': 3, 'x': .08, 'b': 112, 's': 22, 'd': .15},
    {'m': 1, 'x': .15, 'b': 60, 's': 30, 'd': .35}, {'m': 0, 'x': .25, 'b': 14, 's': 46, 'd': .9},
    {'m': 3, 'x': .36, 'b': 96, 's': 24, 'd': .2}, {'m': 2, 'x': .44, 'b': 44, 's': 32, 'd': .45},
    {'m': 1, 'x': .54, 'b': 118, 's': 20, 'd': .12}, {'m': 0, 'x': .6, 'b': 18, 's': 40, 'd': .75},
    {'m': 3, 'x': .7, 'b': 76, 's': 26, 'd': .3}, {'m': 1, 'x': .8, 'b': 26, 's': 42, 'd': .85},
    {'m': 2, 'x': .9, 'b': 104, 's': 24, 'd': .18}, {'m': 3, 'x': .97, 'b': 50, 's': 30, 'd': .5},
]

CLOUDS_JS = r"""
const L=[-0.45,0.75,-0.5], LL=Math.hypot(...L);
const cv=document.getElementById('c'), g=cv.getContext('2d');
const reduce=STILL||matchMedia('(prefers-reduced-motion: reduce)').matches;
const clouds=FLOCK.map(f=>({...f,pts:MESHES[f.m].v.map(()=>({ox:0,oy:0,vx:0,vy:0,sx:0,sy:0}))}));
let mouse=null, mx=0.5, last=performance.now();
document.body.addEventListener('mousemove',e=>{mouse={x:e.clientX,y:e.clientY};});
document.body.addEventListener('mouseleave',()=>{mouse=null;});
document.body.addEventListener('click',e=>{
  if(reduce) return; let best=null,bd=1e9;
  for(const c of clouds) for(const p of c.pts){const d=Math.hypot(p.sx-e.clientX,p.sy-e.clientY); if(d<bd){bd=d;best=c;}}
  if(!best||bd>90) return;
  best.pts.forEach(p=>{const dx=p.sx-e.clientX,dy=p.sy-e.clientY,d=Math.hypot(dx,dy)||1,f=6+Math.random()*9;
    p.vx+=dx/d*f; p.vy+=dy/d*f-Math.random()*3;});
});
function frame(now){
  requestAnimationFrame(frame);
  if(document.hidden) return;
  const dt=Math.min(0.05,(now-last)/1000); last=now;
  const W=cv.clientWidth,H=cv.clientHeight,dpr=Math.min(devicePixelRatio||1,2);
  if(cv.width!==Math.round(W*dpr)){cv.width=Math.round(W*dpr);cv.height=Math.round(H*dpr);}
  g.setTransform(dpr,0,0,dpr,0,0); g.clearRect(0,0,W,H);
  mx+=((mouse?mouse.x/W:0.5)-mx)*(reduce?1:0.06);
  for(const c of clouds.slice().sort((a,b)=>a.d-b.d)){
    if(!reduce){c.x+=dt*(0.004+0.01*c.d); if(c.x>1.12) c.x=-0.2;}
    const mesh=MESHES[c.m], ang=(mx-0.5)*0.7*(0.4+c.d)+(reduce?0:Math.sin(now/4000+c.m)*0.06);
    const ca=Math.cos(ang),sa=Math.sin(ang), cx=c.x*W+(mx-0.5)*-70*c.d, by=H-c.b;
    const P=mesh.v.map((v,i)=>{
      const x=v[0]*ca+v[2]*sa, z=-v[0]*sa+v[2]*ca, p=c.pts[i];
      p.sx=cx+x*c.s; p.sy=by-v[1]*c.s;
      if(!reduce){
        if(mouse){const dx=p.sx+p.ox-mouse.x,dy=p.sy+p.oy-mouse.y,d=Math.hypot(dx,dy),R=85;
          if(d<R&&d>0.1){const f=(R-d)/R*1.6;p.vx+=dx/d*f;p.vy+=dy/d*f;}}
        p.vx+=-p.ox*0.05; p.vy+=-p.oy*0.05; p.vx*=0.84; p.vy*=0.84; p.ox+=p.vx; p.oy+=p.vy;
      }
      return [p.sx+p.ox,p.sy+p.oy,z,x,v[1]];
    });
    const tris=mesh.t.map(t=>[t,(P[t[0]][2]+P[t[1]][2]+P[t[2]][2])/3]).sort((a,b)=>b[1]-a[1]);
    const alpha=0.55+0.45*c.d;
    for(const [t] of tris){
      const A=P[t[0]],B=P[t[1]],C=P[t[2]];
      const u=[B[3]-A[3],B[4]-A[4],B[2]-A[2]], w=[C[3]-A[3],C[4]-A[4],C[2]-A[2]];
      const n=[u[1]*w[2]-u[2]*w[1],u[2]*w[0]-u[0]*w[2],u[0]*w[1]-u[1]*w[0]], nl=Math.hypot(...n)||1;
      const k=0.35+0.65*Math.abs((n[0]*L[0]+n[1]*L[1]+n[2]*L[2])/nl/LL);
      g.fillStyle='rgba('+Math.round(214+41*k)+','+Math.round(222+31*k)+','+Math.round(228+21*k)+','+alpha+')';
      g.strokeStyle='rgba(98,150,119,'+(0.18+0.2*c.d)+')'; g.lineWidth=0.7;
      g.beginPath(); g.moveTo(A[0],A[1]); g.lineTo(B[0],B[1]); g.lineTo(C[0],C[1]); g.closePath(); g.fill(); g.stroke();
    }
    for(const q of P){
      const near=mouse?Math.max(0,1-Math.hypot(q[0]-mouse.x,q[1]-mouse.y)/110):0;
      if(near>0){g.fillStyle='rgba(119,125,167,'+(0.18*near)+')'; g.beginPath(); g.arc(q[0],q[1],2+5*near,0,6.283); g.fill();}
      g.fillStyle=near>0?'rgba(61,99,80,'+(0.5+0.5*near)+')':'rgba(98,150,119,'+(0.35+0.3*c.d)+')';
      g.beginPath(); g.arc(q[0],q[1],1.1+0.9*c.d+near,0,6.283); g.fill();
    }
  }
}
requestAnimationFrame(frame);
"""


@lru_cache(maxsize=2)
def clouds_html(still: bool = False) -> str:
    """The interactive cloud strip (a components.html iframe): low-poly cloud meshes drawn as
    shaded triangles with a dot on every corner. Dots near the cursor drift aside and glow; a
    click makes a cloud burst and settle. Still with Flyover's Reduce motion setting (still=True)
    or the system's reduced-motion preference.
    Decorative only: nothing on it is needed to use the page."""
    meshes = (ASSETS / 'lowpoly-clouds.json').read_text(encoding='utf-8')
    flock = json.dumps(CLOUD_FLOCK, separators=(',', ':'))
    return ('<!doctype html><html><head><meta charset="utf-8"><style>'
            'html,body{margin:0;height:100%;overflow:hidden;background:linear-gradient(#F7F4EF,#E8EDEF);'
            'cursor:default}canvas{display:block;width:100%;height:100%}</style></head>'
            '<body aria-hidden="true"><canvas id="c"></canvas><script>'
            f'const STILL={json.dumps(still)};const MESHES={meshes};const FLOCK={flock};'
            f'{CLOUDS_JS}</script></body></html>')
