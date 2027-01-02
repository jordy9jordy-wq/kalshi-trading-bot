// app.js: the Research page. One view with the results; a click on any of them fills the page with that one thing (focus.js), and so does a click on what is inside it.
// Reads only the files made by research/lab/export.py and strategy_page.py. Nothing here trades, and what was not measured says so.
import { h, hide, mini } from './charts.js';
import { focus } from './focus.js';
import { $, get, D, X, load, F, N, pc, sg, c1, tone, verdict, state, mark, draw, flush, say, under, pic, note, door, doors, added } from './core.js';
import { TREE, score, gain, hundred, far, buys, trust, ready } from './more.js';
const key = p => p.join('/'), arrow = d => h('svg', { class: 'ic', viewBox: '0 0 16 16', 'aria-hidden': 'true' }, h('path', { d })), LEFT = 'M10 3 5 8l5 5', RIGHT = 'M6 3l5 5-5 5';

// ---- the first view: three results, four doors
const tile = (id, cls, name, figure, line, picture, label) => h('button', { class: 'tile ' + cls, type: 'button', 'data-open': id }, h('span', { class: 'n', text: name }), h('span', { class: 'v', text: figure }), h('span', { class: 'l', text: line }), label && mark(label), draw(picture, 'mini'));
function home() {
  const q = hundred(), up = gain(), c = score(), p = X.plan, r = p?.rule, d = far(), [n, first] = buys();
  return h('div', { class: 'home' },
    r ? tile('money', '', 'Money, on paper', c1(r.cents_per_trade), 'a contract after fees, on old windows. New ones decide.', x => mini.line(x, added([p.curve.rule]).ys[0]), state(r.cents_per_trade_range)) : h('div', { class: 'tile' }, h('span', { class: 'n', text: 'Money, on paper' }), h('span', { class: 'v', text: 'Not measured' })),
    tile('better', tone(up), verdict(up, 'More right calls', 'Fewer right calls', 'Right calls'), sg(c.up, 1, '%'), `From ${q[0] + q[2]} to ${q[0] + q[1]} right in 100. Kalshi\u2019s price is as right: ${Math.round(100 * trust().k)}. So no profit shown.`, x => mini.squares(x, q[0] + q[1])),
    tile('wrong', '', 'Still wrong', `${pc(1 - c.new, 0)}`, 'Mostly close to the line.', x => mini.bars(x, [['close', d[0].wrong], ['between', d[1].wrong], ['far', d[2].wrong]])),
    h('div', { class: 'doors' }, r && door('strategy', 'The strategy', 'One buy, held'), door('new', 'New windows', `${N(n)} of ${N(first)} buys`), door('windows', 'Window by window', 'Calendar'), door('tried', 'Tried so far', `${N(X.sum.registry.length)} tests`)));
}

// ---- what has been opened
function find(path) {
  let node = { kids: TREE }, side = null; const at = [];
  for (const s of path) { const k = Object.hasOwn(node.kids || {}, s) ? node.kids[s] : null, one = k ? null : node.one?.(s), next = k && !k.hide?.() ? k : one; if (!next) break; if (next.needs && !D[next.needs]) return { node: { ...next, kids: null, small: null, say: null, label: null, facts: null, view: () => [pic(null, note('Loading these windows.'))] }, at: [...at, s], wait: next.needs }; const L = one ? node.list?.() || [] : [], i = L.indexOf(s); side = one && L.length > 1 ? { prev: L[i - 1], next: L[i + 1] } : null; node = next; at.push(s); } return { node, at, side };
}
function opened(here, node) {      // the small print stands at the end of the line under the picture, or below everything when there is no such line
  const seen = node.view(here), print = node.small && h('button', { class: 'print', type: 'button', 'data-open': `${here}/small`, text: 'Small print' }), at = print && seen.at(-1)?.matches?.('.pic') && seen.at(-1).querySelector(':scope > figcaption'); if (at) at.append(print);
  return [node.say && say(node.say()), under(node.label?.(), node.facts?.()), ...seen, doors(here, node), !at && print];
}
let page, side = null, turn = 0, shownAt = null;
function paint(path) {
  hide(); let print = path.at(-1) === 'small'; const { node, at, side: s, wait } = find(print ? path.slice(0, -1) : path), me = ++turn, here = at.join('/'); side = null; if (print && !node.small) print = false;
  const shown = at.length > 0, name = print ? `${node.name}: small print` : node.name; if (!print && s) side = { at: at.slice(0, -1), ...s };
  const held = document.activeElement, mark = held?.closest('#bar') ? held.getAttribute('aria-label') : null, opens = held?.dataset?.open, again = b => b && b !== document.activeElement && b.focus({ preventScroll: true });      // what had the keyboard keeps it when a part is drawn again
  const go = (to, label, d) => h('button', { class: 'b sq', type: 'button', disabled: !to, 'aria-label': label, onclick: () => page.swap([...side.at, to]) }, arrow(d));
  $('#bar').replaceChildren(...[shown && h('button', { class: 'b back', type: 'button', 'data-back': '' }, arrow(LEFT), 'Back'), h('h1', { text: shown ? name : 'Research' }), h('span', { class: 'sp' }), side && go(side.prev, 'The one before', LEFT), side && go(side.next, 'The next one', RIGHT), !shown && location.pathname.startsWith('/static/') && h('a', { class: 'b', href: '/', text: 'Terminal' })].filter(Boolean));
  if (mark) again([...document.querySelectorAll('#bar .sq')].find(b => b.getAttribute('aria-label') === mark && !b.disabled));
  document.title = shown ? `${name}, Research` : 'Research'; $('#foot').hidden = shown;
  const fill = box => { try { box.append(...(print ? [pic(null, ...node.small().filter(Boolean).map(note))] : opened(here, node)).filter(Boolean)); } catch (e) { console.error(e); box.append(pic(null, note('This part could not be shown: ' + e.message))); } flush(); };
  const full = print ? [...at, 'small'] : at, same = key(full) === shownAt, old = same && $('[data-sheet]'); shownAt = key(full);
  if (!shown) { $('#view').replaceChildren(home()); flush(); if (same && opens) again(document.querySelector(`[data-open="${opens}"]`)); return full; }
  const box = old || h('section', { class: 'sheet stackv', 'data-sheet': '', tabindex: -1, 'aria-label': name });
  if (old) { old.style.minHeight = old.offsetHeight + 'px'; setTimeout(() => { old.style.minHeight = ''; }, 500); old.replaceChildren(); } else $('#view').replaceChildren(box);      // the same thing once more (a file arrived, the window changed size): the place stays
  fill(box); if (old && opens) again([...box.querySelectorAll('[data-open]')].find(b => b.dataset.open === opens));
  if (wait) load(wait).then(() => { if (me === turn) page.again(); }, () => { if (me === turn) box.replaceChildren(pic(null, note('These windows could not be read. Go back and open them again.'))); });
  return wait ? null : full;
}

addEventListener('keydown', e => { const to = e.key === 'ArrowLeft' ? side?.prev : e.key === 'ArrowRight' ? side?.next : null; if (to && !e.altKey && !e.ctrlKey && !e.metaKey) { e.preventDefault(); page.swap([...side.at, to]); } });
let w = innerWidth, tm; addEventListener('resize', () => { clearTimeout(tm); tm = setTimeout(() => { if (innerWidth === w && page?.path.length) return; w = innerWidth; page?.again(); }, 150); });
Promise.all([get('summary.json'), get('strategy.json').catch(() => null), load('unseen')]).then(([s, p]) => { X.sum = s; X.plan = p; $('#foot').textContent = `Research only. Nothing here trades. Numbers made ${F({ month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }).format(new Date(p && p.built > s.built ? p.built : s.built))} CT.`; page = focus(paint); ready(); }).catch(e => { console.error(e); $('#view').replaceChildren(pic(null, note('The results could not be read: ' + e.message))); });
