// core.js: what every part of the page shares: the choices, how numbers and times are written, and the closed rows.
import { cases } from './calc.js';
import { h } from './charts.js';
export const $ = s => document.querySelector(s), get = async f => { const r = await fetch('data/' + f, { cache: 'no-cache' }); if (!r.ok) throw Error(f + ' ' + r.status); return r.json(); };
export const MARKS = [12, 10, 7, 5, 3, 1], NAME = { n: 'New', o: 'Old bot', k: 'Kalshi' }, KEY = { n: 'new', o: 'old', k: 'ka' };
export const PERIOD = { unseen: ['Unseen windows', 'Never used to build the new forecast. Opened once. The old bot was replayed on them.'], log: ["The bot's own log", 'What the running bot really saved, Dec 17 to 28. These days lie inside the unseen period.'], older: ['Building months', 'The new forecast was chosen on these months, each scored by a model that knew only earlier ones. Expect it to look a little better here. The old bot was replayed.'] };
const saved = (() => { try { return JSON.parse(localStorage.getItem('ws.research')) || {}; } catch (e) { return {}; } })(), url = new URLSearchParams(location.hash.slice(1));
export const S = { tab: 'result', period: 'unseen', mark: 10, base: 'o', group: '', day: null, win: null, ...(saved.tab ? { tab: saved.tab } : {}), ...Object.fromEntries([...url].map(([k, v]) => [k, k === 'mark' ? +v : v])) };
export const D = {}, X = { sum: null, plan: null };                    // D: the windows of each period; X: the two files with results
export const load = async p => D[p] ||= await get(p + '.json');
export const keep = () => { try { localStorage.setItem('ws.research', JSON.stringify({ tab: S.tab })); } catch (e) {} try { history.replaceState(null, '', '#' + new URLSearchParams(Object.entries(S).filter(([k, v]) => v != null && v !== '' && (k === 'tab' || S.tab === 'windows')))); } catch (e) {} };
export const F = o => new Intl.DateTimeFormat('en-US', { timeZone: 'America/Chicago', ...o });
const fDay = F({ month: 'short', day: 'numeric' }), fTime = F({ hour: 'numeric', minute: '2-digit' }), fKey = F({ year: 'numeric', month: '2-digit', day: '2-digit' }); export const fLong = F({ weekday: 'long', month: 'long', day: 'numeric' });
export const dstr = t => fDay.format(t * 1000), tstr = t => fTime.format(t * 1000), key = t => { const [m, d, y] = fKey.format(t * 1000).split('/'); return `${y}-${m}-${d}`; };
export const pc = (v, d = 1) => v == null ? 'not measured' : (100 * v).toFixed(d) + '%', sg = (v, d = 1, u = '') => { if (v == null) return 'not measured'; const t = Math.abs(v).toFixed(d); return (+t === 0 ? '' : v > 0 ? '+' : '\u2212') + t + u; }, N = v => v.toLocaleString('en-US'), usd = (v, d = 0) => (v < 0 ? '\u2212' : '') + '$' + Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
export const c1 = v => sg(v, 1, '\u00a2'), rg = (v, d = 1) => `${sg(v[0], d)} to ${sg(v[1], d)}`, near = p => (100 * p).toFixed(p > .485 && p < .515 && p !== .5 ? 1 : 0) + '%';      // 49.6% must not read as 50%
export const verdict = (r, up, dn, not) => !r ? not : r[0] > 0 ? up : r[1] < 0 ? dn : not;

// ---- the pieces. A chart is drawn once its place is on the page, because it needs to know how wide it is.
let later = []; export const draw = f => { const b = h('div'); later.push(() => f(b)); return b; }; export const flush = () => { const q = later; later = []; for (const f of q) f(); };
export const point = (kind, name, figure, line, tip) => h('div', { class: 'pt ' + kind, tabindex: tip ? 0 : null, tip }, h('span', { class: 'n', text: name }), h('span', { class: 'v', text: figure }), h('span', { class: 'l' }, line));
export const three = (...p) => h('section', { class: 'k3', 'aria-label': 'In three points' }, p);
export const pic = (title, below, ...kids) => h('figure', { class: 'pic' }, h('h2', { text: title }), kids, h('figcaption', { text: below }));
export const card = (title, note, ...kids) => h('section', { class: 'sec' }, title && h('h2', { text: title }), note && h('p', { class: 'note', text: note }), ...kids);
export const note = t => h('p', { class: 'note', text: t });
const open = new Set(); export const forget = () => open.clear();
export function row(name, answer, build) {                             // one closed row with its short answer on the right; what is inside is made when it is opened
  const id = S.tab + '/' + name, box = h('div', { class: 'wide' }), d = h('details', { class: 'more', open: open.has(id) }, h('summary', {}, name, h('span', { class: 'r', text: answer })), box);
  const fill = () => { if (!box.firstChild) { try { box.append(...[build(box)].flat().filter(Boolean)); } catch (e) { console.error(e); box.append(note('This part could not be shown: ' + e.message)); } } };
  if (open.has(id)) fill(); d.addEventListener('toggle', () => { if (d.open) { open.add(id); fill(); flush(); } else open.delete(id); }); return d;
}
export const table = (head, rows, cls = '') => h('div', { class: 'wrap' }, h('table', { class: 't ' + cls }, h('thead', {}, h('tr', {}, head.map((t, i) => h('th', { class: i ? 'num' : null, scope: 'col', text: t })))), h('tbody', {}, rows.map(r => h('tr', {}, r.map((v, i) => h('td', { class: i ? 'num' : null, text: v })))))));
export const words = (head, rows, cls = '') => h('div', { class: 'wrap' }, h('table', { class: 't ' + cls }, h('thead', {}, h('tr', {}, head.map(t => h('th', { scope: 'col', text: t })))), h('tbody', {}, rows.map(r => h('tr', {}, r.map(v => h('td', {}, v)))))));
export const legend = (...k) => h('div', { class: 'legend' }, k.map(([c, t]) => h('span', {}, h('i', { class: 'sw ' + c }), t)));
export const pick = (label, opts, val, set) => h('select', { 'aria-label': label, onchange: e => set(e.target.value) }, opts.map(([v, t, off]) => h('option', { value: v, text: t, selected: String(v) === String(val), disabled: off })));
export const hasOld = (p, m) => D[p].marks[m].o != null, slice = (p, g) => { if (!g) return null; const [name, i] = g.split('|'); return D[p].groups[name] ? { name, i: +i } : null; }, rowsAt = (p, m, g) => cases(D[p], m, slice(p, g));
export function added(sets) { const day = (t, net) => { const m = new Map(); t.forEach((v, i) => { const d = Math.floor((v - 21600) / 86400); m.set(d, (m.get(d) || 0) + net[i]); }); return m; }, M = sets.map(q => day(q.t, q.net)), all = M.flatMap(m => [...m.keys()]), a = Math.min(...all), b = Math.max(...all), xs = []; for (let d = a; d <= b; d++) xs.push(d * 86400 + 64800); return { xs, ys: M.map(m => { let s = 0; return xs.map((_, i) => s += m.get(a + i) || 0); }) }; }
export const dollars = v => (v < 0 ? '\u2212$' : '$') + Math.abs(v).toFixed(Math.abs(v) < 10 && v % 1 ? 2 : 0);
