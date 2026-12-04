/* Your route: the spinning globe and the world map that builds itself, shard by shard.
 *
 * Runs in the page (st.html with JavaScript). Streamlit can send this again on any rerun, so
 * each canvas or map is wired once (data-wired) and every loop stops when its element leaves
 * the page. Without this script the page still works: the globe is a caption, and the map
 * shows every finished piece in colour straight away.
 */
(function () {
  var still = (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);

  function norm(v) { var l = Math.hypot(v[0], v[1], v[2]); return [v[0] / l, v[1] / l, v[2] / l]; }
  function v3(lat, lon) {
    var a = lat * Math.PI / 180, b = lon * Math.PI / 180;
    return [Math.cos(a) * Math.sin(b), Math.sin(a), Math.cos(a) * Math.cos(b)];
  }
  function inside(lat, lon, poly) {
    var c = false;
    for (var i = 0, j = poly.length - 1; i < poly.length; j = i++) {
      var y1 = poly[i][0], x1 = poly[i][1], y2 = poly[j][0], x2 = poly[j][1];
      if ((y1 > lat) !== (y2 > lat) && lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1)) c = !c;
    }
    return c;
  }
  function icosphere(n) {
    var t = (1 + Math.sqrt(5)) / 2;
    var V = [[-1, t, 0], [1, t, 0], [-1, -t, 0], [1, -t, 0], [0, -1, t], [0, 1, t], [0, -1, -t], [0, 1, -t],
      [t, 0, -1], [t, 0, 1], [-t, 0, -1], [-t, 0, 1]].map(norm);
    var F = [[0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11], [1, 5, 9], [5, 11, 4], [11, 10, 2],
      [10, 7, 6], [7, 1, 8], [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9], [4, 9, 5], [2, 4, 11],
      [6, 2, 10], [8, 6, 7], [9, 8, 1]];
    for (var k = 0; k < n; k++) {
      var cache = {}, NF = [];
      var mid = function (a, b) {
        var key = a < b ? a + '_' + b : b + '_' + a;
        if (cache[key] == null) {
          var p = V[a], q = V[b];
          V.push(norm([(p[0] + q[0]) / 2, (p[1] + q[1]) / 2, (p[2] + q[2]) / 2]));
          cache[key] = V.length - 1;
        }
        return cache[key];
      };
      F.forEach(function (f) {
        var ab = mid(f[0], f[1]), bc = mid(f[1], f[2]), ca = mid(f[2], f[0]);
        NF.push([f[0], ab, ca], [f[1], bc, ab], [f[2], ca, bc], [ab, bc, ca]);
      });
      F = NF;
    }
    return {V: V, F: F};
  }
  function mix(a, b, t) {
    var p = function (h, i) { return parseInt(h.slice(1 + i * 2, 3 + i * 2), 16); };
    return [0, 1, 2].map(function (i) { return p(a, i) * (1 - t) + p(b, i) * t; });
  }

  // ---- The globe: low-poly, blue, turning on its own; drag to spin it (with inertia) ----
  function globe(cv) {
    var cfg = JSON.parse(cv.getAttribute('data-globe'));
    var land = cfg.land, hub = cfg.hub, cities = cfg.cities, label = cfg.label;
    var calm = still || cfg.still;
    var dpr = Math.min(2, window.devicePixelRatio || 1), S = 330, R = 132, cx = S / 2, cy = S / 2;
    cv.width = S * dpr; cv.height = S * dpr;
    var ctx = cv.getContext('2d'); ctx.scale(dpr, dpr);
    var ico = icosphere(3), V = ico.V;
    var faces = ico.F.map(function (f, i) {
      var c = norm([0, 1, 2].map(function (k) { return (V[f[0]][k] + V[f[1]][k] + V[f[2]][k]) / 3; }));
      var lat = Math.asin(c[1]) * 180 / Math.PI, lon = Math.atan2(c[0], c[2]) * 180 / Math.PI;
      var isLand = lat < -68 || land.some(function (p) { return inside(lat, lon, p); });
      var h = ((i * 2654435761) >>> 0) % 1000 / 1000;
      return {f: f, c: c, land: isLand, ph: h * 6.28,
        base: isLand ? mix('#8FD0A0', '#5FA172', h * .8) : mix('#62A6E6', '#3E7CC9', h)};
    });
    var L = norm([-0.45, 0.6, 0.66]);
    var arcs = cities.map(function (city, i) {
      var a = v3(city[0], city[1]), b = v3(hub[0], hub[1]);
      var om = Math.acos(Math.max(-1, Math.min(1, a[0] * b[0] + a[1] * b[1] + a[2] * b[2]))), pts = [];
      for (var k = 0; k <= 48; k++) {
        var u = k / 48, s1 = Math.sin((1 - u) * om) / Math.sin(om), s2 = Math.sin(u * om) / Math.sin(om);
        var lift = 1.06 + 0.16 * Math.sin(Math.PI * u) * (om / Math.PI);
        pts.push([(a[0] * s1 + b[0] * s2) * lift, (a[1] * s1 + b[1] * s2) * lift, (a[2] * s1 + b[2] * s2) * lift]);
      }
      return {pts: pts, phase: i * 0.11, a: a};
    });
    var g = {rotY: 2.2, tilt: -0.42, vel: 0, drag: false, lastX: 0, lastY: 0, lastT: 0};
    cv.addEventListener('pointerdown', function (e) {
      g.drag = true; g.vel = 0; g.lastX = e.clientX; g.lastY = e.clientY; g.lastT = performance.now();
      try { cv.setPointerCapture(e.pointerId); } catch (err) { /* older browsers */ }
      cv.style.cursor = 'grabbing';
    });
    cv.addEventListener('pointermove', function (e) {
      if (!g.drag) return;
      var now = performance.now(), dx = e.clientX - g.lastX, dy = e.clientY - g.lastY;
      g.rotY += dx * 0.009;
      g.tilt = Math.max(-1.1, Math.min(0.6, g.tilt - dy * 0.006));
      g.vel = dx * 0.009 / Math.max(8, now - g.lastT);
      g.lastX = e.clientX; g.lastY = e.clientY; g.lastT = now;
    });
    var up = function () { if (g.drag) { g.drag = false; cv.style.cursor = 'grab'; } };
    ['pointerup', 'pointercancel', 'pointerleave'].forEach(function (name) { cv.addEventListener(name, up); });
    cv.addEventListener('keydown', function (e) {  // arrow keys turn it too
      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        e.preventDefault(); g.rotY += e.key === 'ArrowLeft' ? -0.25 : 0.25;
        if (calm) draw(performance.now());
      }
    });
    var t0 = performance.now();
    function draw(now) {
      var dt = Math.min(50, now - t0); t0 = now;
      if (!g.drag) {
        if (Math.abs(g.vel) > 0.00005) { g.rotY += g.vel * dt; g.vel *= 0.95; }
        else if (!calm && !document.hidden) g.rotY += 0.00012 * dt;
      }
      var cY = Math.cos(g.rotY), sY = Math.sin(g.rotY), cX = Math.cos(g.tilt), sX = Math.sin(g.tilt);
      var rot = function (p) {
        var x = p[0] * cY - p[2] * sY, z1 = p[0] * sY + p[2] * cY;
        return [x, p[1] * cX - z1 * sX, p[1] * sX + z1 * cX];
      };
      ctx.clearRect(0, 0, S, S);
      var halo = ctx.createRadialGradient(cx, cy, R * .9, cx, cy, R * 1.18);
      halo.addColorStop(0, 'rgba(98,166,230,.45)'); halo.addColorStop(1, 'rgba(98,166,230,0)');
      ctx.fillStyle = halo; ctx.beginPath(); ctx.arc(cx, cy, R * 1.18, 0, 7); ctx.fill();
      var RV = V.map(rot);
      faces.forEach(function (fc) {
        var n = rot(fc.c);
        if (n[2] <= 0) return;
        var sh = Math.max(0.72, Math.min(1.14, 0.74 + 0.42 * Math.max(0, n[0] * L[0] + n[1] * L[1] + n[2] * L[2])));
        if (!fc.land && !calm) sh *= 1 + 0.07 * Math.sin(now / 650 + fc.ph);  // the sea shimmers
        var col = 'rgb(' + fc.base.map(function (x) { return Math.min(255, Math.round(x * sh)); }).join(',') + ')';
        var a = RV[fc.f[0]], b = RV[fc.f[1]], c = RV[fc.f[2]];
        ctx.fillStyle = col; ctx.strokeStyle = col; ctx.lineWidth = 0.6;
        ctx.beginPath(); ctx.moveTo(cx + a[0] * R, cy - a[1] * R); ctx.lineTo(cx + b[0] * R, cy - b[1] * R);
        ctx.lineTo(cx + c[0] * R, cy - c[1] * R); ctx.closePath(); ctx.fill(); ctx.stroke();
      });
      var shine = ctx.createRadialGradient(cx - R * .42, cy - R * .45, R * .05, cx - R * .3, cy - R * .3, R * 1.1);
      shine.addColorStop(0, 'rgba(255,255,255,.32)'); shine.addColorStop(.45, 'rgba(255,255,255,.06)');
      shine.addColorStop(1, 'rgba(20,40,90,.12)');
      ctx.fillStyle = shine; ctx.beginPath(); ctx.arc(cx, cy, R, 0, 7); ctx.fill();
      var vis = function (p) { return p[2] > 0 || p[0] * p[0] + p[1] * p[1] > 1.0; };
      var time = now / 1000;
      ctx.lineCap = 'round';
      arcs.forEach(function (arc) {
        var P = arc.pts.map(rot), pen = false;
        ctx.strokeStyle = '#D9473A'; ctx.lineWidth = 2; ctx.setLineDash([5, 6]);
        ctx.lineDashOffset = calm ? 0 : -time * 22;
        ctx.beginPath();
        P.forEach(function (p) {
          if (!vis(p)) { pen = false; return; }
          var x = cx + p[0] * R, y = cy - p[1] * R;
          if (pen) ctx.lineTo(x, y); else { ctx.moveTo(x, y); pen = true; }
        });
        ctx.stroke(); ctx.setLineDash([]);
        var q = P[Math.floor((((time * 0.12 + arc.phase) % 1) + 1) % 1 * (P.length - 1))];
        if (!calm && vis(q)) { ctx.fillStyle = '#D9473A'; ctx.beginPath(); ctx.arc(cx + q[0] * R, cy - q[1] * R, 3.2, 0, 7); ctx.fill(); }
        var o = rot(arc.a);
        if (o[2] > 0) {
          ctx.fillStyle = '#FFFDF9'; ctx.strokeStyle = '#D9473A'; ctx.lineWidth = 2;
          ctx.beginPath(); ctx.arc(cx + o[0] * R, cy - o[1] * R, 3.6, 0, 7); ctx.fill(); ctx.stroke();
        }
      });
      var h = rot(v3(hub[0], hub[1]));
      if (h[2] > 0) {
        ctx.fillStyle = '#3D6350'; ctx.strokeStyle = '#FFFDF9'; ctx.lineWidth = 2.5;
        ctx.beginPath(); ctx.arc(cx + h[0] * R, cy - h[1] * R, 6, 0, 7); ctx.fill(); ctx.stroke();
        ctx.font = '800 12px Nunito, sans-serif'; ctx.fillStyle = '#28323C';
        ctx.fillText(label, cx + h[0] * R + 10, cy - h[1] * R + 4);
      }
    }
    function frame(now) {
      if (!document.body.contains(cv)) return;  // Streamlit replaced it: stop
      draw(now);
      requestAnimationFrame(frame);
    }
    if (calm) { draw(performance.now()); cv.addEventListener('pointermove', function () { if (g.drag) draw(performance.now()); }); }
    else requestAnimationFrame(frame);
  }

  // ---- The world map: a finished step's piece flies in as shards from all over the page ----
  function world(box) {
    // Every finished piece arrives in colour. The pieces this tab hasn't watched being built
    // yet (sessionStorage) go back to gray and fly in once the map is on screen, so a step
    // finished at the top of the page still gets its animation when the student scrolls down.
    var KEY = 'flyoverWorldShown', to = +box.getAttribute('data-to'), from = +box.getAttribute('data-from');
    try { var kept = window.sessionStorage.getItem(KEY); if (kept !== null) from = Math.min(+kept, to); } catch (e) { /* private mode */ }
    function remember(n) { try { window.sessionStorage.setItem(KEY, String(n)); } catch (e) { /* private mode */ } }
    var pending = Array.prototype.slice.call(box.querySelectorAll('.fly-world-piece')).filter(function (el) {
      return +el.getAttribute('data-piece') >= from;
    });
    function show(el) { el.style.opacity = 1; }
    if (!pending.length || still || box.getAttribute('data-still') === '1' || !window.fetch) { remember(to); return; }
    pending.forEach(function (el) { el.style.opacity = 0; });
    var cv = box.querySelector('.fly-world-shards'), shards = null, started = false;
    fetch(box.getAttribute('data-shards')).then(function (r) { return r.json(); })
      .then(function (d) { shards = d; maybeStart(); })
      .catch(function () { pending.forEach(show); remember(to); });
    var seen = false;
    if ('IntersectionObserver' in window) {
      // Play it when the student can see the map, not while they are still at the top.
      var io = new IntersectionObserver(function (entries) {
        if (entries.some(function (e) { return e.isIntersecting; })) { seen = true; io.disconnect(); maybeStart(); }
      }, {threshold: 0.35});
      io.observe(box.querySelector('.fly-world-base'));
    } else { seen = true; }
    function maybeStart() {
      if (started || !shards || !seen) return;
      started = true;
      var idx = from;
      (function next() {
        if (idx >= to || !document.body.contains(box)) return;
        var el = box.querySelector('.fly-world-piece[data-piece="' + idx + '"]');
        assemble(idx, function () { if (el) show(el); idx += 1; remember(idx); setTimeout(next, 120); });
      })();
    }
    function assemble(idx, done) {
      var rect = cv.getBoundingClientRect(), dpr = Math.min(2, window.devicePixelRatio || 1);
      var piece = shards.pieces[idx];
      if (!piece || !rect.width) { done(); return; }
      cv.width = rect.width * dpr; cv.height = rect.height * dpr;
      var ctx = cv.getContext('2d'); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      var CW = rect.width, CH = rect.height, mapH = CH / 2.4, oy = mapH * 1.2, rnd = Math.random;
      var list = piece.map(function (q) {
        var pts = [[q[0], q[1]], [q[2], q[3]], [q[4], q[5]]].map(function (p) { return [p[0] / 10000 * CW, oy + p[1] / 10000 * mapH]; });
        var tx = (pts[0][0] + pts[1][0] + pts[2][0]) / 3, ty = (pts[0][1] + pts[1][1] + pts[2][1]) / 3;
        var side = rnd();
        var sx = side < .5 ? rnd() * CW : (side < .75 ? -40 : CW + 40), sy = side < .5 ? rnd() * CH * .55 : rnd() * CH;
        return {pts: pts.map(function (p) { return [p[0] - tx, p[1] - ty]; }), tx: tx, ty: ty, sx: sx, sy: sy,
          col: shards.pal[q[6]], rot: (rnd() - .5) * 9, swirl: (rnd() - .5) * 220, delay: rnd() * 650, dur: 750 + rnd() * 550};
      });
      var end = Math.max.apply(null, list.map(function (p) { return p.delay + p.dur; })), t0 = performance.now();
      function frame(now) {
        var t = now - t0;
        ctx.clearRect(0, 0, CW, CH);
        list.forEach(function (p) {
          var u = Math.max(0, Math.min(1, (t - p.delay) / p.dur));
          if (u <= 0) return;
          var e = Math.pow(u, 2.4);  // slow, then pulled in fast: the magnet
          var dx = p.tx - p.sx, dy = p.ty - p.sy, len = Math.hypot(dx, dy) || 1;
          var off = p.swirl * Math.sin(Math.PI * e) * (1 - e);
          var x = p.sx + dx * e - dy / len * off, y = p.sy + dy * e + dx / len * off, k = .55 + .45 * e;
          ctx.save(); ctx.translate(x, y); ctx.rotate(p.rot * (1 - e)); ctx.scale(k, k);
          ctx.globalAlpha = Math.min(1, u * 5);
          ctx.fillStyle = p.col; ctx.strokeStyle = p.col; ctx.lineWidth = .8;
          ctx.beginPath(); ctx.moveTo(p.pts[0][0], p.pts[0][1]); ctx.lineTo(p.pts[1][0], p.pts[1][1]);
          ctx.lineTo(p.pts[2][0], p.pts[2][1]); ctx.closePath(); ctx.fill(); ctx.stroke();
          ctx.restore();
        });
        if (t < end + 60) { requestAnimationFrame(frame); return; }
        done();
        setTimeout(function () { ctx.clearRect(0, 0, CW, CH); }, 380);
      }
      requestAnimationFrame(frame);
    }
  }

  document.querySelectorAll('canvas.fly-globe').forEach(function (cv) {
    if (cv.dataset.wired) return;
    cv.dataset.wired = '1';
    globe(cv);
  });
  document.querySelectorAll('.fly-world').forEach(function (box) {
    if (box.dataset.wired) return;
    box.dataset.wired = '1';
    world(box);
  });
})();
