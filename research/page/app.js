// app.js: the Research page. Each tab opens with three points and one picture; everything else waits in closed rows (more.js).
// Reads only the files made by research/lab/export.py and strategy_page.py. Nothing here trades, and what was not measured says so.
import { compare, right, cases } from './calc.js';
import { h, lines, forest, hide } from './charts.js';
import { $, get, S, D, X, load, keep, F, fLong, dstr, tstr, key, pc, sg, N, c1, near, verdict, draw, flush, point, three, pic, card, note, row, forget, rg, legend, pick, hasOld, added, dollars, NAME, KEY, PERIOD } from './core.js';
import * as M from './more.js';
const TABS = { result: 'Result', strategy: 'Strategy', windows: 'Windows', tried: 'Tried' };

// ---- Result: is it better, by how much, what does it still get wrong
function hundred(c) {                                                   // the counts as squares out of a hundred, by largest remainder
  const v = [c.both, c.onlyNew, c.onlyOld, c.none].map(x => 100 * x / c.n), q = v.map(Math.floor); let left = 100 - q.reduce((a, b) => a + b); [0, 1, 2, 3].sort((a, b) => (v[b] - q[b]) - (v[a] - q[a])).slice(0, left).forEach(i => q[i]++); return q;
}
function squares(box, q) {
  const W = Math.max(300, box.clientWidth), C = W < 640 ? 10 : 20, R = 100 / C, g = W < 640 ? 4 : 6, a = (W - g * (C - 1)) / C, H = R * a + g * (R - 1), s = h('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': `Of 100 windows: ${q[0]} both right, ${q[1]} only the new one right, ${q[2]} only the old bot right, ${q[3]} both wrong` }); let i = 0;
  ['both', 'new', 'old', 'none'].forEach((k, j) => { for (let n = 0; n < q[j]; n++, i++) { const c = C === 20 ? Math.floor(i / R) : i % C, r = C === 20 ? i % R : Math.floor(i / C); s.append(h('rect', { class: 'q-' + k, x: c * (a + g), y: r * (a + g), width: a, height: a, rx: 2 })); } }); box.replaceChildren(s);
}
function result() {
  const { sum, plan } = X, H = sum.holdout?.primary?.result, A = cases(D.unseen, 10).filter(r => r.o != null), c = compare(A, 'o'), up = H ? H.uplift_range : c.upRange, q = hundred(c), r = plan?.rule, m = r?.cents_per_trade_range, far = M.distance(A);
  return [three(
    point(verdict(up, 'up', 'dn', ''), verdict(up, 'More right calls', 'Fewer right calls', 'Right calls'), sg(c.up, 1, '%'), `${q[0] + q[1]} of 100 right. The old bot: ${q[0] + q[2]}. The goal was +8%.`, `${pc(c.new)} against ${pc(c.old)} on ${N(c.n)} windows.\n95% range ${sg(up[0], 1, '%')} to ${sg(up[1], 1, '%')}.`),
    r ? point('', 'Money, on paper', c1(r.cents_per_trade), verdict(m, 'a contract, on older windows only.', 'a contract. It loses.', 'a contract. That can be luck.'), `Updated strategy, ${N(r.trades)} buys, May to August.\n95% range ${sg(m[0], 1)} to ${sg(m[1], 1)}\u00a2`) : point('words', 'Money, on paper', 'Not measured', ''),
    point('', 'Still wrong', pc(1 - c.new, 0), 'Mostly when Bitcoin is close to the line.', `${pc(far[0].share, 0)} of its misses are close to the line`)),
  pic('100 windows, the same ones for both', `One square is one window in a hundred. ${N(c.n)} windows the new forecast had never seen, with 10 minutes left.`, draw(x => squares(x, q)),
    h('div', { class: 'keys' }, [['both', q[0], 'both right'], ['up', q[1], 'only the new one right'], ['dn', q[2], 'only the old bot right'], ['none', q[3], 'both wrong']].map(([k, n, t]) => h('span', {}, h('i', { class: 'sw ' + k }), h('b', { class: 'num', text: n }), t)))),
  row('Where the gain comes from', M.gainShort(A, c), () => M.gain(A, c)),
  row('When it is wrong', `close to the line ${pc(far[0].wrong, 0)}, far away ${pc(far[2].wrong, 0)}`, () => M.wrong(A, far)),
  row("Against Kalshi's price", M.priceShort(), () => M.price()),
  row('How sure is the gain?', H ? `${sg(up[0], 1)} to ${sg(up[1], 1)}%, goal was 8%` : '', () => M.sure(c, up)),
  row('The count on new windows', M.countShort(), () => M.newWindows()),
  row('Other months, minutes and groups', 'pick and compare', box => M.compareView(box))];
}

// ---- Strategy: what the updated one does, and what it did on older windows
function strategy() {
  const P = X.plan; if (!P) return [three(point('words', 'Updated strategy', 'Not measured yet', ''))];
  const r = P.rule, o = P.same.old, t = P.same.two, m = r.cents_per_trade_range, B = added([{ t: P.pair.t, net: P.pair.two }, { t: P.pair.t, net: P.pair.old }]), b = P.same.better, top = P.caps.find(k => k.cap === .8);
  const K = P.market?.['Dec 10 to Mar 18'], w = K?.['A with the market, held'], a = K?.['B1 against it, scalp, out with 2 minutes left'];
  const older = [point(m[1] < 0 ? 'dn' : '', 'On older windows', c1(r.cents_per_trade), verdict(m, 'a contract, fees paid. New windows decide.', 'a contract, fees paid. It lost.', 'a contract, fees paid. Not shown to make money.'), `${N(r.trades)} buys, May to August 2026\nwon ${pc(r.won)}, needed ${pc(r.needed)}\n95% range ${sg(m[0], 1)} to ${sg(m[1], 1)}\u00a2`),
    point('', 'The old strategy', c1(o.cents_per_trade), `a contract, on ${N(o.trades)} buys.`, `95% range ${sg(o.cents_per_trade_range[0], 1)} to ${sg(o.cents_per_trade_range[1], 1)}\u00a2\nThe updated one on the same windows: ${c1(t.cents_per_trade)}`),
    point('words', 'What it does', 'One buy, held to the end', 'Paper only, switched off.')];
  const same = () => [`Dollars added up, one contract each time, ${N(o.windows)} windows from May to August. Worked out afterwards, not real money.`, legend(['new', 'Updated'], ['old', 'Old']), draw(x => lines(x, { xs: B.xs, series: [{ key: 'old', name: 'Old', y: B.ys[1] }, { key: 'new', name: 'Updated', y: B.ys[0] }], zero: true, height: x.clientWidth < 600 ? 240 : 320, right: 66, fmtX: v => dstr(v), fmtY: dollars, name: 'dollars added up, updated and old' }))];
  const top3 = w ? three(
    point(w.range[1] < 0 ? 'dn' : '', 'With the market', c1(w.cents), verdict(w.range, P.late_price ? "a contract last winter, when Kalshi's price was slow. Not proof." : 'a contract on last winter. Not proof yet.', 'a contract. It loses.', 'a contract. That can be luck.'), `${N(w.buys)} buys of Kalshi's favorite, winter windows it had never seen\nwon ${pc(w.won / 100)}, needed ${pc(w.needed / 100)}\n95% range ${rg(w.range)}\u00a2`),
    point('', 'Against it, as a scalp', c1(a.cents), 'a contract. Holding did better.', `${N(a.buys)} buys, the same windows\n95% range ${rg(a.range)}\u00a2`),
    point('words', 'What it does', 'One buy, held to the end', 'Paper only, switched off.')) : three(...older);
  return [top3,
  w ? pic('With the market, or against it', 'Cents a contract after fees. The bar is the 95% range: when it crosses the line, it can be luck. The number of buys is in brackets.', draw(x => forest(x, { rows: M.marketRows(P.market), fmt: v => sg(v, 1, '\u00a2'), left: 'loses', right: 'makes money', col: innerWidth >= 700 ? 400 : 200, name: 'cents a contract with and against the market' }))) : pic('The same windows, updated and old', ...same()),
  w && row('Every way we tried, and the prices really paid', P.late_price ? `a minute later ${c1(P.late_price['Dec 10 to Mar 18']['a minute later'].cents)}` : 'only the favorite held up', () => M.market(P)),
  w && row('Updated and old, on the same windows', `${c1(t.cents_per_trade)} against ${c1(o.cents_per_trade)}`, () => [three(...older), card('The same windows, both by their own rule', ...same())]),
  row('What it does, step by step', 'two looks, one buy, held', () => M.steps(P.now)),
  row('Is it better than the old one?', b[1] > 0 ? 'yes, on older windows' : b[2] < 0 ? 'no, worse' : 'ahead, not shown', () => M.better(P)),
  row(`All ${N(r.trades)} buys, May to August`, `won ${pc(r.won)}, needed ${pc(r.needed)}`, () => M.allBuys(P)),
  row('How much it may pay', P.now ? `${Math.round(100 * P.now.cap)}\u00a2 at most, and 2\u00a2 under break-even` : '', () => M.caps(P)),
  P.votes && row('The old strategies, as advice', M.votesShort(P.votes), () => M.votes(P.votes)),
  row('What changed from the old one', 'fewer bets, same size, no early sale', () => M.changed(P.now)),
  row('The count that decides', P.count ? `${N(P.count.buys[0])} of ${N(P.count.first)} buys` : 'not started', () => M.decides(P)),
  row('The first, simpler rule', M.simpleShort(), () => M.simple())].filter(Boolean);
}

// ---- Windows: one window at a time
const weekFiles = {}; let turn = 0;
function windows() {
  const P = D[S.period], b = S.base === 'o' && hasOld(S.period, 10) ? 'o' : 'k', R = cases(P, 10).filter(r => r[b] != null), by = new Map(); for (const r of R) { const k = key(r.t); if (!by.has(k)) by.set(k, []); by.get(k).push(r); }
  const tie = r => b === 'o' && Math.abs(r.o - .5) < 5e-5, loss = r => (r[b] - r.y) ** 2 - (r.n - r.y) ** 2, days = [...by.keys()].sort().reverse(), who = b === 'o' ? 'the old bot' : "Kalshi's price";
  const fixed = R.filter(r => right(r.n, r.y) && !right(r[b], r.y) && !tie(r)).sort((p, q) => loss(q) - loss(p)).slice(0, 10), broke = R.filter(r => !right(r.n, r.y) && right(r[b], r.y) && !tie(r)).sort((p, q) => loss(p) - loss(q)).slice(0, 10);
  const mode = by.has(S.day) || S.day === 'broke' ? S.day : 'fixed', isDay = by.has(mode), L = mode === 'fixed' ? fixed : mode === 'broke' ? broke : by.get(mode); if (!L.some(r => P.ticks[r.i] === S.win)) S.win = L.length ? P.ticks[L[0].i] : null;
  const go = v => { S.day = v; S.win = null; render(); }, B = (k, t, on) => h('button', { class: 'b', type: 'button', 'aria-pressed': String(on), text: t, onclick: () => go(k) }), kind = r => right(r.n, r.y) ? right(r[b], r.y) ? 'both' : 'new' : right(r[b], r.y) ? 'old' : 'none', say = { both: 'both right', new: 'only the new one right', old: `only ${who} right`, none: 'both wrong' };
  const bar = h('div', { class: 'pick', style: 'margin:0' }, B('fixed', '10 biggest fixes', mode === 'fixed'), B('broke', '10 new mistakes', mode === 'broke'), B(days[0], 'By day', isDay), isDay && pick('Day', days.map(d => { const q = by.get(d), g = q.reduce((s, r) => s + right(r.n, r.y) - right(r[b], r.y), 0); return [d, `${dstr(q[0].t)}: ${q.length} windows, ${sg(g, 0) || '0'} right`]; }), mode, go), h('span', { class: 'sp' }), 'Against', pick('Against', [['o', 'the old bot', !hasOld(S.period, 10)], ['k', "Kalshi's price"]], b, v => { S.base = v; S.win = null; render(); }), 'in', pick('Period', X.sum.scopes.map(s => [s, PERIOD[s][0].toLowerCase().replace("bot's", "bot's")]), S.period, async v => { await load(v); S.period = v; S.day = S.win = null; render(); }));
  const strip = h('div', { class: 'strip' + (isDay ? '' : ' ten'), role: 'group', 'aria-label': 'Windows' }, L.map(r => h('button', { type: 'button', class: isDay ? 's-' + kind(r) : null, 'aria-pressed': String(P.ticks[r.i] === S.win), 'aria-label': `${dstr(r.t)}, ${tstr(r.t)}`, tip: `${dstr(r.t)}, ${tstr(r.t)}\nsettled ${r.y ? 'YES' : 'NO'}\nnew ${near(r.n)}, ${b === 'o' ? 'old bot' : 'Kalshi'} ${near(r[b])}\n${say[kind(r)]}`, text: isDay ? null : dstr(r.t), onclick: () => { S.win = P.ticks[r.i]; render(true); } })));
  const box = h('div', { class: 'stackv' }), r = L.find(r => P.ticks[r.i] === S.win); if (r) one(box, P, r, b).catch(e => { console.error(e); box.append(h('div', { class: 'pic' }, note('The details of this window could not be read: ' + e.message))); }); else box.append(h('div', { class: 'pic' }, note('No window in this list.')));
  return [bar, h('div', { class: 'pic' }, strip, h('p', { class: 'note', style: 'margin-top:10px', text: isDay ? `One square is one window, in order of time. Green: only the new one was right. Red: only ${who}. Gray: both right. Dark: both wrong.` : mode === 'fixed' ? `Here ${who} was wrong and the new forecast right.` : `Here ${who} was right and the new forecast wrong.` })), box];
}
async function one(box, P, r, b) {
  const tick = P.ticks[r.i], me = ++turn, t = r.t, y = r.y, chance = (p, name, kindOf) => { const ok = right(p, y), tie = kindOf === 'o' && Math.abs(p - .5) < 5e-5; return point('', name, near(p), h('span', {}, tie ? 'No opinion, counted as YES. ' : `chance of YES. `, h('b', { class: ok ? 'up' : 'dn', text: ok ? 'Right' : 'Wrong' }))); };
  const first = point(y ? 'up' : 'dn', 'It settled', y ? 'YES' : 'NO', `${fLong.format(t * 1000).replace(/^\w+, /, '')}, ${tstr(t)} to ${tstr(t + 900)}`), P3 = three(first, chance(r.n, 'New forecast', 'n'), r.o != null ? chance(r.o, 'Old bot', 'o') : chance(r.k, "Kalshi's price", 'k')); box.replaceChildren(P3);
  const f = new Date(Math.floor(t / 604800) * 6048e5).toISOString().slice(0, 10), J = await (weekFiles[f] ||= get(`week/${f}.json`)), w = J[tick]; if (me !== turn) return; if (!w) throw Error('no saved details');
  const W = M.window(P, r, w, f); first.querySelector('.l').textContent += `. ${W.end}`;
  box.append(pic('Bitcoin against the line', 'Dollars above or below the line. The forecast was made with 10 minutes left; the last minute, shaded, decides.', draw(W.price)),
    row('Chance of YES, minute by minute', `Kalshi said ${near(r.k)}`, () => W.odds()), row('Why', W.short, () => W.why()), row('What moved each forecast', W.moved, () => W.push()), row('What it would have bought', W.bought, () => W.trades()), row('Small print', tick, () => W.small())); flush();
}

// ---- Tried: everything that was looked at
function tried() {
  const { sum, plan } = X, I = M.ideas(plan), good = I.filter(i => i.range[1] < 0), wide = innerWidth >= 700;
  return [three(
    point('', 'New ideas that helped', `${good.length} of ${I.length}`, good.length ? 'made the forecast better on older windows.' : 'None made the forecast better on older windows.'),
    point('', 'Tests written down', N(sum.registry.length), 'The failed ones are in the list too.'),
    point('', 'Sources read', N(sum.sources.length), 'Videos and papers, each with what we found.')),
  pic('What each new idea did to the error', good.length < I.length ? 'Left of the line is better. The bar is the 95% range: when it crosses the line, nothing is shown.' : 'Left of the line is better. The bar is the 95% range.', draw(x => forest(x, { rows: I.map(i => ({ name: i.name, value: i.value, range: i.range, tip: i.tip })), fmt: v => sg(v, Math.abs(v % 1) < 1e-9 ? 0 : 1), left: 'helps', right: 'hurts', col: wide ? 400 : 200, name: 'change in the error of the chance by idea' }))),
  plan?.votes && row('The old strategies, asked for advice', M.votesShort(plan.votes), () => M.votes(plan.votes)),
  row("What each idea adds to Kalshi's price", `${(sum.ideas || []).length} ideas, building months`, () => M.adds()),
  row("The old bot's own signals", M.signalsShort(), () => M.signals()),
  row('Could luck alone do this?', M.luckShort(), () => M.luck()),
  row('Would more past data help?', 'not shown to help', () => M.more()),
  row('Every test', `${N(sum.registry.length)} lines`, () => M.registry()),
  row('Every source', `${N(sum.sources.length)} videos and papers`, () => M.sources())].filter(Boolean);
}

const VIEW = { result, strategy, windows, tried };
async function render(quiet) {
  hide(); if (!VIEW[S.tab]) S.tab = 'result'; if (!X.sum.scopes.includes(S.period)) S.period = X.sum.scopes[0]; await load('unseen'); if (S.tab === 'windows') await load(S.period);
  $('#tabs').replaceChildren(...Object.entries(TABS).map(([k, t]) => h('button', { class: 'b', type: 'button', role: 'tab', 'aria-selected': String(k === S.tab), text: t, onclick: () => { if (S.tab !== k) { S.tab = k; forget(); render(); scrollTo(0, 0); } } }))); keep();
  const v = $('#view'), y = scrollY; try { v.replaceChildren(...VIEW[S.tab]()); flush(); } catch (e) { console.error(e); v.replaceChildren(h('div', { class: 'pic' }, note('This part could not be shown: ' + e.message))); } if (quiet) scrollTo(0, y);
}
let w = innerWidth, tm; addEventListener('resize', () => { if (innerWidth === w) return; w = innerWidth; clearTimeout(tm); tm = setTimeout(() => render(true), 150); });
if (location.pathname.startsWith('/static/')) $('.bar').append(h('a', { class: 'b', href: '/', text: 'Terminal' }));
Promise.all([get('summary.json'), get('strategy.json').catch(() => null)]).then(async ([s, p]) => { X.sum = s; X.plan = p; $('#foot').textContent = `Research only. Nothing here trades. Numbers made ${F({ month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }).format(new Date(p && p.built > s.built ? p.built : s.built))} CT.`; await render(); }).catch(e => { console.error(e); $('#view').replaceChildren(h('div', { class: 'pic' }, note('The results could not be read: ' + e.message))); });
