// charts.js: small SVG charts. Every mark answers to the mouse and to a tap; the same numbers are in the table under each chart.
const NS = 'http://www.w3.org/2000/svg', tip = document.getElementById('tip');
export function h(tag, at = {}, ...kids) {
  const svg = ['svg', 'g', 'line', 'rect', 'path', 'circle', 'text'].includes(tag), e = svg ? document.createElementNS(NS, tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(at)) { if (v == null || v === false) continue; if (k === 'text') e.textContent = v; else if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else if (k === 'tip') hint(e, v); else e.setAttribute(k, v === true ? '' : v); }
  for (const c of kids.flat()) if (c != null && c !== false) e.append(c); return e;
}
export function show(text, x, y) { tip.textContent = text; tip.hidden = false; const w = tip.offsetWidth, k = tip.offsetHeight; tip.style.left = Math.max(6, Math.min(innerWidth - w - 6, x + 14)) + 'px'; tip.style.top = (y + 18 + k > innerHeight ? Math.max(6, y - k - 12) : y + 18) + 'px'; }
export const hide = () => { tip.hidden = true; };
export function hint(e, text) { const f = v => typeof text === 'function' ? text(v) : text; e.addEventListener('pointermove', v => show(f(v), v.clientX, v.clientY)); e.addEventListener('pointerdown', v => show(f(v), v.clientX, v.clientY)); e.addEventListener('pointerleave', hide); e.addEventListener('focus', () => { const r = e.getBoundingClientRect(); show(f(), r.left, r.bottom); }); e.addEventListener('blur', hide); }
addEventListener('scroll', hide, true);

const nice = (a, b, n) => { const s = (b - a) / n || 1, p = 10 ** Math.floor(Math.log10(s)), k = [1, 2, 2.5, 5, 10].map(q => q * p).find(q => q >= s), o = []; for (let v = Math.ceil(a / k - 1e-9) * k; v <= b + 1e-9 * k; v += k) o.push(Math.abs(v) < k * 1e-9 ? 0 : v); return o; };
const frame = (W, H, name) => h('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': name });
const width = box => Math.max(300, Math.round(box.clientWidth || 600));

export function track(box, { value, range, marks, lo, hi, fmt, name }) {          // one number with its range on a line, beside the marks to reach
  const W = width(box), H = 84, L = 14, x = v => L + (Math.max(lo, Math.min(hi, v)) - lo) / (hi - lo) * (W - 2 * L), s = frame(W, H, name);
  s.append(h('line', { class: 'ax', x1: L, x2: W - L, y1: 46, y2: 46 }));
  for (const v of nice(lo, hi, Math.min(8, W / 90))) s.append(h('line', { class: 'ax', x1: x(v), x2: x(v), y1: 42, y2: 50 }), h('text', { x: x(v), y: 68, 'text-anchor': 'middle', text: fmt(v) }));
  s.append(h('line', { class: 'zero', x1: x(0), x2: x(0), y1: 30, y2: 56 }));
  for (const m of marks) s.append(h('line', { class: 'ref', x1: x(m.v), x2: x(m.v), y1: 22, y2: 58 }), h('text', { x: x(m.v), y: 14, 'text-anchor': m.anchor || 'middle', text: m.name }));
  if (range) s.append(h('rect', { x: x(range[0]), y: 40, width: Math.max(2, x(range[1]) - x(range[0])), height: 12, rx: 6, fill: 'var(--new)', opacity: .32 }));
  s.append(h('circle', { class: 'd-new dot', cx: x(value), cy: 46, r: 9 }), h('rect', { class: 'hit', x: 0, y: 20, width: W, height: 44, tip: `${fmt(value)}\n${range ? `95% range ${fmt(range[0])} to ${fmt(range[1])}` : 'too few days for a range'}` })); box.replaceChildren(s);
}

export function lines(box, { series, x, xs, fmtX, fmtY, zero, height = 220, marks = [], name, dots, lo, hi, band, right = 78 }) {   // series: [{key, name, y: []}] over shared xs
  const W = width(box), H = height, L = 46, R = right, T = 14, B = 26, all = series.flatMap(q => q.y).filter(v => v != null), pad = (Math.max(...all) - Math.min(...all)) * .08 || 1;
  let a = lo ?? Math.min(...all, zero ? 0 : Infinity) - pad, b = hi ?? Math.max(...all, zero ? 0 : -Infinity) + pad; const x0 = x ? x[0] : xs[0], x1 = x ? x[1] : xs[xs.length - 1], X = v => L + (v - x0) / (x1 - x0 || 1) * (W - L - R), Y = v => T + (b - v) / (b - a) * (H - T - B), s = frame(W, H, name);
  if (band) s.append(h('rect', { x: X(band.from), y: T, width: Math.max(1, X(band.to) - X(band.from)), height: H - T - B, fill: 'var(--sf2)' }));
  for (const v of nice(a, b, Math.max(3, H / 55))) s.append(h('line', { class: v === 0 && zero ? 'zero' : 'ax', x1: L, x2: W - R, y1: Y(v), y2: Y(v) }), h('text', { x: L - 8, y: Y(v) + 4, 'text-anchor': 'end', text: fmtY(v, true) }));
  const tx = fmtX.ticks || nice(Math.min(x0, x1), Math.max(x0, x1), Math.max(3, W / 130)); for (const v of tx) s.append(h('text', { x: X(v), y: H - 6, 'text-anchor': 'middle', text: fmtX(v) }));
  for (const m of marks) s.append(h('line', { class: 'ref', x1: X(m.x), x2: X(m.x), y1: T, y2: H - B }), h('text', { x: X(m.x) + 6, y: T + 11, text: m.name }));
  for (const q of series) { let d = '', on = false; xs.forEach((v, i) => { if (q.y[i] == null) { on = false; return; } d += `${on ? 'L' : 'M'}${X(v).toFixed(1)} ${Y(q.y[i]).toFixed(1)}`; on = true; }); s.append(h('path', { class: 'l-' + q.key, d, opacity: q.faint ? .5 : null })); if (dots || q.dots) xs.forEach((v, i) => q.y[i] != null && s.append(h('circle', { class: `d-${q.key} dot`, cx: X(v), cy: Y(q.y[i]), r: 5 }))); }
  const ends = series.filter(q => q.label !== false).map(q => { let i = q.y.length - 1; while (i >= 0 && q.y[i] == null) i--; return i < 0 ? null : { q, y: Y(q.y[i]), x: X(xs[i]) }; }).filter(Boolean).sort((m, n) => m.y - n.y); ends.forEach((e, i) => { if (i && e.y - ends[i - 1].at < 15) e.at = ends[i - 1].at + 15; else e.at = e.y; });
  const over = ends.length ? Math.max(0, ends[ends.length - 1].at - (H - B)) : 0; for (const e of ends) s.append(h('text', { class: 's', x: Math.min(W - R + 8, e.x + 9), y: e.at - over + 4, text: e.q.name }));
  const cur = h('line', { class: 'zero', y1: T, y2: H - B, visibility: 'hidden' }), hit = h('rect', { class: 'hit', x: L - 6, y: 0, width: W - L - R + 12, height: H }); s.append(cur, hit);
  const at = ev => { const r = s.getBoundingClientRect(), v = x0 + ((ev.clientX - r.left) / r.width * W - L) / (W - L - R) * (x1 - x0); let i = 0; xs.forEach((q, j) => { if (Math.abs(q - v) < Math.abs(xs[i] - v)) i = j; }); cur.setAttribute('x1', X(xs[i])); cur.setAttribute('x2', X(xs[i])); cur.setAttribute('visibility', 'visible'); show(fmtX(xs[i], true) + '\n' + series.filter(q => q.y[i] != null).map(q => `${q.name}  ${fmtY(q.y[i])}`).join('\n'), ev.clientX, ev.clientY); };
  hit.addEventListener('pointermove', at); hit.addEventListener('pointerdown', at); hit.addEventListener('pointerleave', () => { cur.setAttribute('visibility', 'hidden'); hide(); }); box.replaceChildren(s);
}

export function forest(box, { rows, fmt, name, left, right: rgt, key = 'new', col = 210, span }) {              // one row per thing: a dot and its range, zero in the middle; on a phone the name stands above its line
  const W = width(box), thin = W < 520, C = thin ? 6 : Math.min(col, W * .5), N = thin ? 10 : 64, rh = thin ? 42 : 27, H = rows.length * rh + 46, v = (span || rows).flatMap(r => r.head ? [] : r.range ? [r.value, ...r.range] : [r.value]).filter(q => q != null), m = Math.max(...v.map(Math.abs), 1e-9) * 1.06, lo = Math.min(...v) >= 0 ? -m * .12 : -m, hi = Math.max(...v) <= 0 ? m * .12 : m, x = q => C + (q - lo) / (hi - lo) * (W - C - N), s = frame(W, H, name);
  if (x(0) > 8 * left.length) s.append(h('text', { x: x(0) - 8, y: 12, 'text-anchor': 'end', text: left })); if (W - x(0) > 8 * rgt.length) s.append(h('text', { x: x(0) + 8, y: 12, text: rgt }));
  for (const q of nice(lo, hi, Math.max(3, (W - C) / 110))) s.append(h('line', { class: q === 0 ? 'zero' : 'ax', x1: x(q), x2: x(q), y1: 20, y2: H - 22 }), h('text', { x: x(q), y: H - 6, 'text-anchor': 'middle', text: fmt(q) }));
  rows.forEach((r, i) => { const y0 = 20 + rh * i + rh / 2, y = thin ? y0 + 10 : y0, ty = thin ? y0 - 5 : y0 + 4; if (r.head) { s.append(h('text', { class: 'hd', x: 4, y: y0 + 6, text: r.head })); return; } const g = h('g', { class: 'row', tabindex: 0, tip: r.tip || `${r.name}\n${fmt(r.value)}${r.range ? `, 95% range ${fmt(r.range[0])} to ${fmt(r.range[1])}` : ''}${r.n ? `\n${r.n.toLocaleString('en-US')} windows` : ''}` }); const k = r.key || key;
    g.append(h('rect', { class: 'bg', x: 0, y: y0 - rh / 2, width: W, height: rh, rx: 5, fill: 'var(--sf2)', opacity: 0 }), h('text', { class: r.strong ? 's' : null, x: rows[0].head && !thin ? 16 : 4, y: ty, text: thin && r.name.length > (W - 62) / 6.7 ? r.name.slice(0, Math.floor((W - 62) / 6.7) - 1).trimEnd() + '\u2026' : r.name }));
    if (r.value == null) g.append(h('text', thin ? { x: W - 4, y: ty, 'text-anchor': 'end', text: r.why || 'not measured' } : { x: C + 4, y: ty, text: r.why || 'not measured' })); else { if (r.range) g.append(h('line', { x1: x(r.range[0]), x2: x(r.range[1]), y1: y, y2: y, class: 'l-' + k, opacity: r.range[0] > 0 || r.range[1] < 0 ? 1 : .5 })); g.append(h('circle', { class: `d-${k} dot`, cx: x(r.value), cy: y, r: 6 }), h('text', { class: 's', x: W - 4, y: ty, 'text-anchor': 'end', text: fmt(r.value) })); } s.append(g); }); box.replaceChildren(s);
}

export function bars(box, { counts, edges, value, name, fmt, label, height = 190 }) {                     // histogram with one marked value
  const W = width(box), H = height, L = 10, B = 26, T = 24, m = Math.max(...counts), lo = Math.min(edges[0], value), hi = Math.max(edges[edges.length - 1], value), p = (hi - lo) * .06, x = v => L + (v - lo + p) / (hi - lo + 2 * p) * (W - 2 * L), s = frame(W, H, name);
  for (const v of nice(lo - p, hi + p, Math.max(3, W / 110))) s.append(h('text', { x: x(v), y: H - 6, 'text-anchor': 'middle', text: fmt(v) }));
  s.append(h('line', { class: 'zero', x1: L, x2: W - L, y1: H - B, y2: H - B }));
  counts.forEach((c, i) => { if (!c) return; const y = T + (1 - c / m) * (H - B - T), w = Math.max(2, x(edges[i + 1]) - x(edges[i]) - 2); s.append(h('rect', { x: x(edges[i]) + 1, y, width: w, height: H - B - y, rx: Math.min(4, w / 2), class: 'd-old', tip: `${c} shuffled repeats\nbest score ${fmt(edges[i])} to ${fmt(edges[i + 1])}` })); });
  s.append(h('line', { x1: x(value), x2: x(value), y1: T - 6, y2: H - B, stroke: 'var(--new)', 'stroke-width': 3 }), h('text', { class: 's', x: x(value) + 8, y: T + 4, text: label })); box.replaceChildren(s);
}

export function calib(box, { series, name, height = 300 }) {                                               // said against was, with the size of each group
  const W = Math.min(width(box), 560), H = height, L = 46, R = 12, T = 10, B = 40, x = v => L + v * (W - L - R), y = v => T + (1 - v) * (H - T - B), s = frame(W, H, name); s.style.maxWidth = '560px';
  for (const v of [0, .25, .5, .75, 1]) s.append(h('line', { class: 'ax', x1: L, x2: W - R, y1: y(v), y2: y(v) }), h('text', { x: L - 8, y: y(v) + 4, 'text-anchor': 'end', text: v * 100 + '%' }), h('text', { x: x(v), y: H - 22, 'text-anchor': 'middle', text: v * 100 + '%' }));
  s.append(h('line', { class: 'ref', x1: x(0), y1: y(0), x2: x(1), y2: y(1) }), h('text', { x: x(.5), y: H - 4, 'text-anchor': 'middle', text: 'said YES at' }));
  for (const q of series) { q.pts.forEach(p => p.range && s.append(h('line', { class: 'l-' + q.key, x1: x(p.said), x2: x(p.said), y1: y(p.range[0]), y2: y(p.range[1]), opacity: .45 }))); s.append(h('path', { class: 'l-' + q.key, d: q.pts.map((p, i) => `${i ? 'L' : 'M'}${x(p.said)} ${y(p.was)}`).join('') })); }
  for (const q of series) for (const p of q.pts) s.append(h('circle', { class: `d-${q.key} dot`, cx: x(p.said), cy: y(p.was), r: Math.max(4, Math.min(11, 3 + Math.sqrt(p.n) / 4)), tabindex: 0, tip: `${q.name}\nsaid ${(100 * p.said).toFixed(0)}%, was YES ${(100 * p.was).toFixed(0)}%\n${p.n.toLocaleString('en-US')} windows` })); box.replaceChildren(s);
}
