// core.js: what every part of the page shares: the data, how numbers and times are written, and the few pieces everything is made of.
import { cases } from './calc.js';
import { h } from './charts.js';
export const $ = s => document.querySelector(s), get = async f => { const r = await fetch('data/' + f, { cache: 'no-cache' }); if (!r.ok) throw Error(f + ' ' + r.status); return r.json(); };
export const MARKS = [12, 10, 7, 5, 3, 1], NAME = { n: 'New', o: 'Old bot', k: 'Kalshi' };
export const PERIOD = { unseen: ['Unseen windows', 'Never used to build the new forecast.'], log: ["The bot's own log", 'What the running bot really saved, Dec 17 to 28. These days lie inside the unseen period.'], older: ['Building months', 'The new forecast was chosen on these months, each scored by a model that knew only earlier ones. Expect it to look a little better here. The old bot was replayed.'] };
export const D = {}, X = { sum: null, plan: null };                    // D: the windows of each period; X: the two files with results
export const load = async p => D[p] ||= await get(p + '.json');
export const F = o => new Intl.DateTimeFormat('en-US', { timeZone: 'America/Chicago', ...o });
const fDay = F({ month: 'short', day: 'numeric' }), fTime = F({ hour: 'numeric', minute: '2-digit' }), fKey = F({ year: 'numeric', month: '2-digit', day: '2-digit' }); export const fLong = F({ weekday: 'long', month: 'long', day: 'numeric' });
export const dstr = t => fDay.format(t * 1000), tstr = t => fTime.format(t * 1000), key = t => { const [m, d, y] = fKey.format(t * 1000).split('/'); return `${y}-${m}-${d}`; };
export const pc = (v, d = 1) => v == null ? 'not measured' : (100 * v).toFixed(d) + '%', sg = (v, d = 1, u = '') => { if (v == null) return 'not measured'; const t = Math.abs(v).toFixed(d); return (+t === 0 ? '' : v > 0 ? '+' : '\u2212') + t + u; }, N = v => v.toLocaleString('en-US'), usd = (v, d = 0) => (v < 0 ? '\u2212' : '') + '$' + Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
export const c1 = v => sg(v, 1, '\u00a2'), rg = (v, d = 1) => `${sg(v[0], d)} to ${sg(v[1], d)}`, near = p => (100 * p).toFixed(p > .485 && p < .515 && p !== .5 ? 1 : 0) + '%', half = p => Math.abs(p - .5) < 5e-5, named = p => half(p) ? 'no opinion' : p > .5 ? `YES ${near(p)}` : `NO ${near(1 - p)}`;      // 49.6% must not read as 50%; named: the side it picked and how sure it was
export const verdict = (r, up, dn, not) => !r ? not : r[0] > 0 ? up : r[1] < 0 ? dn : not, tone = r => verdict(r, 'up', 'dn', '');

// ---- the pieces. A chart is drawn once its place is on the page, because it needs to know how wide it is.
let later = []; export const draw = (f, cls) => { const b = h('div', { class: cls }); later.push(() => f(b)); return b; }; export const flush = () => { const q = later; later = []; for (const f of q) f(); };
export const tall = (most = 440) => Math.round(Math.max(230, Math.min(most, innerHeight - (innerWidth < 760 ? 560 : 422))));      // a picture as high as the screen allows, so that what opens inside it stays in view
export const say = (...t) => h('p', { class: 'say' }, t), note = t => h('p', { class: 'note', text: t });
export const pic = (below, ...kids) => h('figure', { class: 'pic' }, kids, below && h('figcaption', { text: below }));       // one picture, and under it how to read it
export const point = (kind, name, figure, line) => h('div', { class: 'pt ' + kind }, h('span', { class: 'n', text: name }), h('span', { class: 'v', text: figure }), h('span', { class: 'l' }, line));
export const door = (at, name, answer, cls) => h('button', { class: 'door ' + (cls || ''), type: 'button', 'data-open': at }, h('span', { class: 'n', text: name }), answer != null && h('span', { class: 'a', text: answer }));       // a thing to click: its name, and its answer in a few words
export const doors = (at, node) => { const L = Object.entries(node.kids || {}).filter(([, k]) => !k.hide?.()); return L.length ? h('nav', { class: 'doors', 'aria-label': 'More about this' }, L.map(([id, k]) => door(`${at}/${id}`, k.name, k.answer?.(), k.tone?.()))) : null; };
export const words = (head, rows, cls = '') => h('div', { class: 'wrap' }, h('table', { class: 't ' + cls }, h('thead', {}, h('tr', {}, head.map(t => h('th', { scope: 'col', text: t })))), h('tbody', {}, rows.map(r => h('tr', {}, r.map(v => h('td', {}, v)))))));
export const keys = (...k) => h('div', { class: 'keys' }, k.map(([c, t, n]) => h('span', {}, h('i', { class: 'sw ' + c }), n != null && h('b', { class: 'num', text: n }), t)));
export const seg = (label, opts, val, set) => h('div', { class: 'seg', role: 'group', 'aria-label': label }, opts.map(([v, t, off]) => h('button', { class: 'b', type: 'button', 'aria-pressed': String(v === val), disabled: off, text: t, onclick: () => set(v) })));
export const rails = L => h('div', { class: 'steps' }, L.flatMap(([t, w, v, c, tip]) => [h('span', { text: t }), h('span', { class: 'rail', tabindex: 0, tip }, h('i', { style: `width:${Math.max(0, Math.min(100, w))}%;background:var(--${c})` })), h('b', { text: v })]));
export const hasOld = (p, m) => D[p].marks[m].o != null, rowsAt = (p, m, g) => cases(D[p], m, g || null);
export function added(sets) { const day = (t, net) => { const m = new Map(); t.forEach((v, i) => { const d = Math.floor((v - 21600) / 86400); m.set(d, (m.get(d) || 0) + net[i]); }); return m; }, M = sets.map(q => day(q.t, q.net)), all = M.flatMap(m => [...m.keys()]), a = Math.min(...all), b = Math.max(...all), xs = []; for (let d = a; d <= b; d++) xs.push(d * 86400 + 64800); return { xs, ys: M.map(m => { let s = 0; return xs.map((_, i) => s += m.get(a + i) || 0); }) }; }
export const dollars = v => (v < 0 ? '\u2212$' : '$') + Math.abs(v).toFixed(Math.abs(v) < 10 && v % 1 ? 2 : 0);
