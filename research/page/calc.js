// calc.js: the same arithmetic as research/lab/stats.py and money.py, so that every filter gives honest numbers for exactly the windows shown.
const EPS = 1e-4;
export const side = p => p >= .5;
export const right = (p, y) => +(side(p) === (y === 1));
const fee = x => .07 * x * (1 - x);

export function cases(S, mark, group) {                       // -> rows of one period at one mark; o is null where the old bot has no forecast
  const M = S.marks[mark], out = [];
  for (let i = 0; i < S.open.length; i++) {
    if (M.n[i] == null || group && S.groups[group.name].of[i] !== group.i) continue;
    out.push({ i, t: S.open[i], y: S.y[i], n: M.n[i] / 1e4, k: M.k[i] / 1e4, b: M.b[i] / 1e4, a: M.a[i] / 1e4, o: M.o && M.o[i] != null ? M.o[i] / 1e4 : null, op: M.op ? M.op[i] : null });
  }
  return out;
}

function rand(seed) { return () => { seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
export function days(rows, cols, stat, draws = 1000) {          // whole days (UTC) drawn with replacement; cols: row -> numbers to add up; stat: sums -> number
  const D = new Map(); for (const r of rows) { const d = Math.floor(r.t / 86400), v = cols(r); let s = D.get(d); if (!s) D.set(d, s = v.map(() => 0)); v.forEach((x, j) => s[j] += x); }
  const A = [...D.values()], n = A.length, g = rand(20261231), out = []; if (n < 5) return null; const w = A[0].length, B = new Float64Array(n * w); A.forEach((v, j) => B.set(v, j * w));
  for (let k = 0; k < draws; k++) { const s = Array(w).fill(0); for (let j = 0; j < n; j++) { const at = (g() * n | 0) * w; for (let q = 0; q < w; q++) s[q] += B[at + q]; } out.push(stat(s)); }
  out.sort((a, b) => a - b); const at = q => { const x = q * (draws - 1), l = Math.floor(x); return out[l] + (out[Math.min(l + 1, draws - 1)] - out[l]) * (x - l); };
  return [at(.025), at(.975)];
}
const late = f => { let v, done = false; return () => { if (!done) { v = f(); done = true; } return v; }; };      // a range takes a thousand draws, so it is made when somebody reads it, and once
const mean = (R, f) => R.reduce((s, r) => s + f(r), 0) / R.length, ll = (p, y) => { const q = Math.min(1 - EPS, Math.max(EPS, p)); return -(y * Math.log(q) + (1 - y) * Math.log(1 - q)); };

export function compare(rows, base, who = 'n') {              // base: 'o' the old bot, 'k' Kalshi's price; who: the forecast set against it
  const R = rows.filter(r => r[base] != null); if (!R.length) return null;
  const a0 = mean(R, r => right(r[base], r.y)), a1 = mean(R, r => right(r[who], r.y)), q = [0, 0, 0, 0];
  for (const r of R) q[(1 - right(r[who], r.y)) * 2 + (1 - right(r[base], r.y))]++;
  const up = late(() => days(R, r => [right(r[base], r.y), right(r[who], r.y)], s => 100 * (s[1] / s[0] - 1))), pt = late(() => days(R, r => [right(r[who], r.y) - right(r[base], r.y), 1], s => 100 * s[0] / s[1])), br = late(() => days(R, r => [(r[who] - r.y) ** 2 - (r[base] - r.y) ** 2, 1], s => s[0] / s[1]));
  const bal = f => { const y = R.filter(r => r.y === 1), n = R.filter(r => r.y === 0); return y.length && n.length ? (mean(y, f) + mean(n, f)) / 2 : null; };
  return { n: R.length, rows: R, old: a0, new: a1, up: 100 * (a1 / a0 - 1), points: 100 * (a1 - a0), both: q[0], onlyNew: q[1], onlyOld: q[2], none: q[3],
    get upRange() { return up(); }, get ptRange() { return pt(); }, get brierRange() { return br(); },
    brier0: mean(R, r => (r[base] - r.y) ** 2), brier1: mean(R, r => (r[who] - r.y) ** 2),
    log0: mean(R, r => ll(r[base], r.y)), log1: mean(R, r => ll(r[who], r.y)), bal0: bal(r => right(r[base], r.y)), bal1: bal(r => right(r[who], r.y)), half: mean(R, r => +(Math.abs(r[base] - .5) < 5e-5)) };
}

export function trade(p, r, cap = 1) {                        // the money rule: buy the side whose chance beats its price and fee, one contract, held to the end; cap: no buy above this price
  const cy = r.a, cn = 1 - r.b, ey = p - cy - fee(cy), en = 1 - p - cn - fee(cn), s = ey > 0 && ey >= en ? 1 : en > 0 ? -1 : 0, pay = s === 1 ? cy : cn;
  if (!s || pay < .01 || pay > .99 || pay > cap + 1e-9) return null; const won = +(s === 1 ? r.y === 1 : r.y === 0); return { s, pay, won, gross: won - pay, fee: fee(pay), net: won - pay - fee(pay) };
}
export function money(rows, who, all = false, cap = 1) {               // the running bot buys nothing when its own signals say nothing (op = 0); all = true counts its 50% as a forecast too
  const R = rows.filter(r => r[who] != null), T = R.map(r => ({ r, x: who === 'o' && !all && r.op === 0 ? null : trade(r[who], r, cap) })), A = T.filter(q => q.x); if (!A.length) return { windows: R.length, trades: 0, curve: [] };
  let c = 0, top = 0, fall = 0; const curve = T.map(q => { c += q.x ? q.x.net : 0; top = Math.max(top, c); fall = Math.max(fall, top - c); return [q.r.t, c]; }), S = k => A.reduce((s, q) => s + q.x[k], 0);
  return { windows: R.length, trades: A.length, won: S('won') / A.length, paid: S('pay') / A.length, needed: (S('pay') + S('fee')) / A.length, gross: S('gross'), fee: S('fee'), net: S('net'), fall, curve,
    cents: 100 * S('net') / A.length, centsRange: days(T.map(q => ({ t: q.r.t, v: q.x ? q.x.net : 0, k: q.x ? 1 : 0 })), q => [q.v, q.k], s => 100 * s[0] / Math.max(1, s[1])), perWindow: 100 * S('net') / R.length };
}
export function reliability(rows, who) {
  const R = rows.filter(r => r[who] != null), out = [];
  for (let k = 0; k < 10; k++) { const B = R.filter(r => Math.min(9, Math.floor(r[who] * 10 + 1e-9)) === k); if (B.length) out.push({ k, n: B.length, said: mean(B, r => r[who]), was: mean(B, r => r.y), range: B.length >= 20 ? days(B, r => [r.y, 1], s => s[0] / s[1], 400) : null }); }
  return out;
}
