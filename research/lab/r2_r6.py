"""Idea R6, a look and not a test: does Kalshi's order book from the owner's recorder say more than the price itself?

The recorder's files are private and stay in DATA/ex; this file holds the code only. The windows (closing Dec 15 to 31 2026) are used up
for verdicts, so nothing here may be called found. `round2.evaluate` does not fit: these windows have no months before them to learn from.

    python -m research.lab.r2_r6 inputs    # book numbers per window and second, how good the recording is, timing check (no results)
    python -m research.lab.r2_r6 selftest  # made-up results: is an effect that was put in found, and is nothing found when there is none
    python -m research.lab.r2_r6 look      # opens the results of these windows

THE PLAN, written before any result was opened. Plus always means: more waits (or arrives) on the YES side.
Eight numbers at second T, each (YES - NO) / (YES + NO), so between -1 and 1, from rows received at or before T:
  top        contracts at the best price
  near       contracts within 3 cents of the best price
  ten        contracts within the best 10 price levels
  far        contracts in those 10 levels but more than 3 cents away (0 when there are none on either side)
  near_60    `near` averaged over the 60 seconds up to T
  near_move  `near` now less that average
  flow_60    contracts added less contracts taken away at the best prices over the last 60 seconds (Cont's order flow imbalance), over all changes
  whole      every waiting contract, from the bot's own 10-second record (Dec 19 to 28 only)
A moment counts when the last book row is at most 5 seconds old, both sides are quoted and the middle price is 3 to 97 cents.
(a) Result: logistic regression on the log odds of the middle price plus one number (in its own standard deviations), moments 12, 10, 7, 5 and 3
    minutes left pooled, ranges from 10,000 draws of whole windows; whole days beside it. Eight numbers are tried, so 99.4% is the range that counts.
    Also the squared error of a forecast fitted without the day it forecasts, with and without the number, and the same per moment.
(b) Price: change of the middle price over the next 10, 30 and 60 seconds on the same two inputs, every 10 seconds from 14 to 2 minutes left;
    once more with the price's own move over the last 10 and 60 seconds added; and what the fifth of moments leaning most to YES gives over the
    fifth leaning most to NO, in cents, to hold against spread and fee.
Check: all again with the price between 10 and 90 cents, where price steps are one whole cent.
"""

from __future__ import annotations

import json
import sqlite3
import sys

import numpy as np
import pandas as pd

from .paths import DATA

OUT = DATA / "r2/r6"
FIRST, LAST = 1797292800, 1798761600  # closes after Dec 15 2026 00:00 and up to the end of Dec 31 (UTC)
NUMBERS = ["top", "near", "ten", "far", "near_60", "near_move", "flow_60", "whole"]
MARKS = (12, 10, 7, 5, 3)
AHEAD = (10, 30, 60)
GRID = range(840, 119, -10)
MAX_AGE, MAX_AGE_BOT = 5.0, 30.0
BOOK = ["yes_bid", "yes_ask", "yes_bid_sz", "yes_ask_sz", "depth_yes_3c", "depth_no_3c", "depth_yes_10", "depth_no_10"]
DRAWS, SEED = 10_000, 20261231
Z80 = 0.8416  # 80% chance to see an effect that is there


def share(a: np.ndarray | float, b: np.ndarray | float) -> np.ndarray:
    """(a - b) / (a + b), and 0 when nothing waits on either side."""
    s = np.asarray(a + b, float)
    return np.where(s > 0, (a - b) / np.where(s > 0, s, 1), 0.0)


def at(ts: np.ndarray, T: float, max_age: float) -> int:
    """Row number of the last row at or before T, or -1 when there is none or it is too old."""
    j = int(np.searchsorted(ts, T, "right")) - 1
    return j if j >= 0 and T - ts[j] <= max_age else -1


def middle(ts: np.ndarray, B: np.ndarray, T: float) -> float:
    j = at(ts, T, MAX_AGE)
    return (B[j, 0] + B[j, 1]) / 2 if j >= 0 else np.nan


def book_numbers(ts: np.ndarray, B: np.ndarray, bts: np.ndarray, W: np.ndarray, T: float) -> list[float] | None:
    """Middle price, its last moves and the eight numbers at T. Takes the whole window and must not use anything after T."""
    j = at(ts, T, MAX_AGE)
    if j < 0 or not np.isfinite(B[j, :2]).all():
        return None
    r = B[j]
    near = share(B[: j + 1, 4], B[: j + 1, 5])
    s = T - np.arange(60)
    k = np.searchsorted(ts, s, "right") - 1
    ok = (k >= 0) & (s - ts[np.maximum(k, 0)] <= MAX_AGE)
    mean60 = near[k[ok]].mean() if ok.sum() >= 45 else np.nan
    a = int(np.searchsorted(ts, T - 60, "right"))
    P, Q = B[max(a - 1, 0) : j, :4], B[max(a - 1, 0) + 1 : j + 1, :4]
    use = (np.diff(ts[max(a - 1, 0) : j + 1]) <= MAX_AGE) & np.isfinite(P).all(1) & np.isfinite(Q).all(1)
    P, Q = P[use], Q[use]
    e = (Q[:, 0] >= P[:, 0]) * Q[:, 2] - (Q[:, 0] <= P[:, 0]) * P[:, 2] - (Q[:, 1] <= P[:, 1]) * Q[:, 3] + (Q[:, 1] >= P[:, 1]) * P[:, 3]
    flow = e.sum() / np.abs(e).sum() if len(e) >= 20 and np.abs(e).sum() > 0 else np.nan
    w = at(bts, T, MAX_AGE_BOT)
    m = (r[0] + r[1]) / 2
    return [m, m - middle(ts, B, T - 10), m - middle(ts, B, T - 60), float(share(r[2], r[3])), near[j], float(share(r[6], r[7])),
            float(share(r[6] - r[4], r[7] - r[5])), mean60, near[j] - mean60, flow, float(share(*W[w])) if w >= 0 else np.nan]  # fmt: skip


def windows() -> pd.DataFrame:
    """Ticker, open and close of the December windows. No result is read here."""
    with sqlite3.connect(f"file:{DATA}/raw/k.db?mode=ro", uri=True) as q:
        return pd.read_sql("select ticker, open_ts, close_ts from m where close_ts > ? and close_ts <= ? order by close_ts", q, params=(FIRST, LAST))


def recordings() -> tuple[dict, dict]:
    """Per ticker the recorder's rows and the bot's whole-book rows, in order of the second they were received."""
    b = pd.read_csv(DATA / "ex/rec_book.csv.gz").sort_values("ts_recv", kind="stable")
    t = pd.read_csv(DATA / "ex/bot_ticks.csv.gz", usecols=["timestamp", "market_ticker", "yes_bid_depth", "no_bid_depth"])
    t["ts"] = (pd.to_datetime(t.timestamp) - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds()
    t = t[(t.yes_bid_depth > 0) & (t.no_bid_depth > 0)].sort_values("ts")
    return (
        {k: (v.ts_recv.to_numpy(), v[BOOK].to_numpy(float), v.latency_ms.to_numpy()) for k, v in b.groupby("ticker")},
        {k: (v.ts.to_numpy(), v[["yes_bid_depth", "no_bid_depth"]].to_numpy(float)) for k, v in t.groupby("market_ticker")},
    )


NONE = (np.empty(0), np.empty((0, 2)))


def table(rec: dict, bot: dict, m: pd.DataFrame, lefts: list[int], spoil: np.random.Generator | None = None) -> pd.DataFrame:
    """One row per window and moment. With `spoil`, every row received after the moment is replaced by noise first."""
    out = []
    for tick, _, close in m.itertuples(index=False):
        if tick not in rec:
            continue
        ts, B, _ = rec[tick]
        bts, W = bot.get(tick, NONE)
        for left in lefts:
            T = close - left
            b, w = B, W
            if spoil is not None:
                b, w = B.copy(), W.copy()
                b[ts > T] = spoil.uniform(0, 1, (int((ts > T).sum()), B.shape[1]))
                w[bts > T] = spoil.uniform(1, 9, (int((bts > T).sum()), 2))
            x = book_numbers(ts, b, bts, w, T)
            if x is not None:
                out.append([tick, close, left, *x, *([np.nan] * 3 if spoil else [100 * (middle(ts, B, T + h) - x[0]) for h in AHEAD])])
    return pd.DataFrame(out, columns=["ticker", "close", "left", "mid", "last10", "last60", *NUMBERS, *(f"next{h}" for h in AHEAD)])


def quality(rec: dict, bot: dict, m: pd.DataFrame) -> dict:
    """How much of the market's life the recorder saw, how old its book is, and whether it agrees with Kalshi's own minute quotes."""
    lo, hi = min(v[0][0] for v in rec.values()), max(v[0][-1] for v in rec.values())
    span = m[(m.open_ts >= lo) & (m.close_ts <= hi)]
    age, late, good = [], [], 0
    for tick, o, c in span.itertuples(index=False):
        s = np.arange(o + 1, c + 1, dtype=float)
        if tick not in rec:
            age.append(np.full(900, np.inf))
            continue
        ts = rec[tick][0]
        j = np.searchsorted(ts, s, "right") - 1
        age.append(np.where(j >= 0, s - ts[np.maximum(j, 0)], np.inf))
        good += bool((age[-1] <= MAX_AGE).mean() >= 0.95)
        late.append(rec[tick][2])
    a, late = np.concatenate(age), np.concatenate(late)
    seen = a[a <= MAX_AGE]
    with sqlite3.connect(f"file:{DATA}/raw/k.db?mode=ro", uri=True) as q:
        k = q.execute("select ticker, end_ts, bc, ac from k where end_ts > ? and end_ts <= ?", (FIRST, LAST)).fetchall()
    agree = {}
    for lag in (-2, -1, -0.5, 0, 0.5, 1, 2):
        d = [abs(middle(*rec[t][:2], e + lag) - (b + c) / 2) for t, e, b, c in k if t in rec and b is not None and c is not None]
        d = np.array(d)[np.isfinite(d)]
        agree[str(lag)] = dict(minutes=len(d), same=float((d < 1e-6).mean()), gap_cents=float(100 * d.mean()))
    return dict(
        windows_in_span=len(span), windows_with_any_row=int(span.ticker.isin(list(rec)).sum()), windows_95_percent_covered=good,
        share_of_seconds_book_at_most={str(v): float((a <= v).mean()) for v in (1, 2, 5)},
        share_of_seconds_in_windows_with_any_row=float((a <= MAX_AGE).sum() / (900 * span.ticker.isin(list(rec)).sum())),
        age_seconds_when_there_p50_p90_p99=[float(v) for v in np.percentile(seen, [50, 90, 99])],
        delay_ms_p50_p95_p99=[float(v) for v in np.percentile(late, [50, 95, 99])],
        windows_in_bot_record=int(span.ticker.isin(list(bot)).sum()),
        against_kalshi_minute_quotes_by_shift_seconds=agree,
    )  # fmt: skip


def inputs() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    m = windows()
    rec, bot = recordings()
    marks = [60 * k for k in MARKS]
    A = table(rec, bot, m, marks)
    G = table(rec, bot, m, list(GRID))
    S = table(rec, bot, m, marks, np.random.default_rng(1))
    cols = ["mid", "last10", "last60", *NUMBERS]
    same = len(A) == len(S) and np.array_equal(A[cols].to_numpy(), S[cols].to_numpy(), equal_nan=True)
    early = table(rec, bot, m.assign(close_ts=m.close_ts - 1), marks)
    both = A.merge(early, on=["ticker", "left"])
    q = dict(
        quality=quality(rec, bot, m),
        timing=dict(rows_compared=len(A), unchanged_when_all_after_T_is_noise=bool(same),
                    share_changed_when_T_moves_one_second=float((both.near_x != both.near_y).mean())),
        moments={str(k): dict(two_sided=int((A.left == 60 * k).sum()), used=int(keep(A)[A.left == 60 * k].sum()),
                              whole=int((keep(A) & A.whole.notna())[A.left == 60 * k].sum())) for k in MARKS},
        grid_rows=int(keep(G).sum()), windows=int(A[keep(A)].ticker.nunique()),
    )  # fmt: skip
    A.to_pickle(OUT / "marks.pkl")
    G.to_pickle(OUT / "grid.pkl")
    (OUT / "inputs.json").write_text(json.dumps(q, indent=1) + "\n")
    print(json.dumps(q, indent=1))
    print(A[keep(A)][["mid", *NUMBERS]].describe().T.round(3).to_string())


def keep(d: pd.DataFrame, lo: float = 0.03, hi: float = 0.97) -> pd.Series:
    return d.mid.between(lo - 1e-9, hi + 1e-9) & d[NUMBERS[:-1]].notna().all(axis=1)


def logit(p: np.ndarray) -> np.ndarray:
    return np.log(p / (1 - p))


def sigmoid(x: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-x))


def draws(group: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """How often each group is drawn (draws x groups) and the group number of each row."""
    u, inv = np.unique(group, return_inverse=True)
    return np.random.default_rng(SEED).multinomial(len(u), np.ones(len(u)) / len(u), DRAWS).astype(np.float32), inv


def logistic(X: np.ndarray, y: np.ndarray, w: np.ndarray | None = None) -> np.ndarray:
    """Logistic regression by Newton's method, one fit per row of weights `w` (draws x rows)."""
    w = np.ones((1, len(y))) if w is None else w
    k = X.shape[1]
    b, XX = np.zeros((len(w), k)), (X[:, :, None] * X[:, None, :]).reshape(len(y), -1)
    for _ in range(12):
        p = sigmoid(b @ X.T)
        step = np.linalg.solve(((w * p * (1 - p)) @ XX).reshape(-1, k, k), ((w * (y - p)) @ X)[:, :, None])[:, :, 0]
        b += step
        if np.abs(step).max() < 1e-8:
            break
    return b


def spread_of(x: np.ndarray) -> dict:
    r = lambda v: [float(k) for k in np.percentile(x, [(100 - v) / 2, 100 - (100 - v) / 2])]  # noqa: E731
    return dict(range95=r(95), range99_4=r(99.4), sd=float(x.std()))


def windows_needed(have: int, size: float, sd: float) -> dict:
    """Windows for an 80% chance that the range misses zero, if the true effect is as large as the one seen: one number, or the best of eight."""
    return {k: int(np.ceil(have * ((z + Z80) * sd / size) ** 2)) for k, z in (("95", 1.96), ("99.4", 2.734))}


def result_part(d: pd.DataFrame, y: np.ndarray, name: str) -> dict:
    """(a) What `name` adds to the price for the settled result."""
    l, z = logit(d.mid.to_numpy()), d[name].to_numpy()
    z = (z - z.mean()) / z.std()
    X = np.column_stack([np.ones(len(z)), l, z])
    c = logistic(X, y)[0]
    fits = {}
    for how, g in (("windows", d.ticker.to_numpy()), ("days", d.close.to_numpy() // 86400)):
        W, inv = draws(g)
        fits[how] = spread_of(np.concatenate([logistic(X, y, W[i : i + 250][:, inv])[:, 2] for i in range(0, DRAWS, 250)]))
    day = d.close.to_numpy() // 86400
    p0, p1 = np.empty(len(y)), np.empty(len(y))
    for u in np.unique(day):
        te = day == u
        p0[te], p1[te] = sigmoid(X[te, :2] @ logistic(X[~te, :2], y[~te])[0]), sigmoid(X[te] @ logistic(X[~te], y[~te])[0])
    W, inv = draws(d.ticker.to_numpy())
    mean = lambda v: (W @ np.bincount(inv, v)) / (W @ np.bincount(inv))  # noqa: E731
    e0, e1, ek = (p0 - y) ** 2, (p1 - y) ** 2, (d.mid.to_numpy() - y) ** 2
    hit = lambda p: float(100 * np.mean((p >= 0.5) == (y == 1)))  # noqa: E731
    n = d.ticker.nunique()
    q = d.left.to_numpy() == 600
    pk = sigmoid(X[q] @ c)
    move = pk * (1 - pk) * c[2] * z[q]
    gain = np.mean(move**2)
    return dict(
        windows=n, moments=len(y), per_sd=float(c[2]), points_at_half=float(25 * c[2]), windows_drawn=fits["windows"], days_drawn=fits["days"],
        needed=windows_needed(n, c[2], fits["windows"]["sd"]), smallest_to_be_seen_points=float(25 * 2.8 * fits["windows"]["sd"]),
        per_mark={str(k): float(logistic(X[d.left == 60 * k], y[d.left == 60 * k])[0][2]) for k in MARKS},
        per_mark_sd={str(k): float(np.sqrt(np.linalg.inv((X[g].T * (pg * (1 - pg))) @ X[g])[2, 2])) for k in MARKS
                     for g in [d.left.to_numpy() == 60 * k] for pg in [sigmoid(X[g] @ logistic(X[g], y[g])[0])]},
        right=dict(kalshi=hit(d.mid.to_numpy()), price_only=hit(p0), with_number=hit(p1)),
        error=dict(kalshi=float(ek.mean()), price_only=float(e0.mean()), with_number=float(e1.mean())),
        error_change_e4=dict(against_price_only=float(1e4 * (e1 - e0).mean()), range95=[float(1e4 * v) for v in np.percentile(mean(e1 - e0), [2.5, 97.5])],
                             against_kalshi=float(1e4 * (e1 - ek).mean()), kalshi_range95=[float(1e4 * v) for v in np.percentile(mean(e1 - ek), [2.5, 97.5])]),
        needed_by_error_at_10_minutes=int(np.ceil((1.96 + Z80) ** 2 * 4 * np.mean(move**2 * pk * (1 - pk)) / gain**2)),
    )  # fmt: skip


def price_part(d: pd.DataFrame, name: str, h: int) -> dict:
    """(b) What `name` says about the middle price h seconds later, in cents."""
    d = d[d[f"next{h}"].notna() & d.last10.notna() & d.last60.notna() & d[name].notna()]
    y, z = d[f"next{h}"].to_numpy(), d[name].to_numpy()
    z = (z - z.mean()) / z.std()
    W, inv = draws(d.ticker.to_numpy())
    out = dict(windows=len(W[0]), moments=len(y))
    base = [np.ones(len(z)), logit(d.mid.to_numpy()), z]
    for how, X in (("plain", np.column_stack(base)), ("with_last_moves", np.column_stack([*base, 100 * d.last10, 100 * d.last60]))):
        k = X.shape[1]
        XX = np.column_stack([np.bincount(inv, X[:, i] * X[:, j]) for i in range(k) for j in range(k)])
        Xy = np.column_stack([np.bincount(inv, X[:, i] * y) for i in range(k)])
        b = np.linalg.solve(XX.sum(0).reshape(k, k), Xy.sum(0))[2]
        s = spread_of(np.linalg.solve((W @ XX).reshape(-1, k, k), (W @ Xy)[:, :, None])[:, 2, 0])
        out[how] = dict(cents_per_sd=float(b), **s, needed=windows_needed(out["windows"], b, s["sd"]))
    lo, hi = z <= np.quantile(z, 0.2), z >= np.quantile(z, 0.8)
    part = lambda g: (W @ np.bincount(inv[g], y[g], W.shape[1])) / (W @ np.bincount(inv[g], minlength=W.shape[1]))  # noqa: E731
    moved = np.abs(y) > 1e-9
    out["top_fifth_less_bottom_fifth_cents"] = dict(value=float(y[hi].mean() - y[lo].mean()), range95=[float(v) for v in np.percentile(part(hi) - part(lo), [2.5, 97.5])])
    out["moved_to_the_heavier_side"] = float(100 * np.mean(np.sign(y[moved]) == np.sign(d[name].to_numpy()[moved])))
    out["share_of_movement_explained"] = float(np.corrcoef(z - np.polyval(np.polyfit(base[1], z, 1), base[1]), y)[0, 1] ** 2)
    return out


def december_results() -> dict[str, float]:
    """Results of the windows of this look only."""
    with sqlite3.connect(f"file:{DATA}/raw/k.db?mode=ro", uri=True) as q:
        r = q.execute("select ticker, result from m where close_ts > ? and close_ts <= ? and result in ('yes', 'no')", (FIRST, LAST)).fetchall()
    return {t: float(v == "yes") for t, v in r}


def line(name: str, r: dict) -> str:
    f = lambda v: "[{:+.3f}, {:+.3f}]".format(*v)  # noqa: E731
    return (f"{name:10s} n={r['windows']}/{r['moments']} per sd {r['per_sd']:+.3f} windows {f(r['windows_drawn']['range95'])} 99.4% {f(r['windows_drawn']['range99_4'])} "
            f"days {f(r['days_drawn']['range95'])} error e4 {r['error_change_e4']['against_price_only']:+.1f} need {r['needed']} / {r['needed_by_error_at_10_minutes']}")  # fmt: skip


def selftest() -> None:
    A = pd.read_pickle(OUT / "marks.pkl")
    A = A[keep(A)]
    z = ((A.near - A.near.mean()) / A.near.std()).to_numpy()
    u = pd.Series(np.random.default_rng(3).uniform(size=A.ticker.nunique()), index=A.ticker.unique())[A.ticker].to_numpy()
    for put in (0.0, 0.5):  # one draw of luck per window, so the moments of a window go together as they do in truth
        print("put in", put, line("near", result_part(A, (u < sigmoid(logit(A.mid.to_numpy()) + put * z)).astype(float), "near")))


def look() -> None:
    A, G, y = pd.read_pickle(OUT / "marks.pkl"), pd.read_pickle(OUT / "grid.pkl"), december_results()
    A = A[A.ticker.isin(list(y))]
    R: dict = {}
    for where, lo, hi in (("3_to_97_cents", 0.03, 0.97), ("10_to_90_cents", 0.10, 0.90)):
        a, g = A[keep(A, lo, hi)], G[keep(G, lo, hi)]
        r = R[where] = dict(result={}, price={})
        print("==", where)
        for name in NUMBERS:
            d = a[a[name].notna()]
            r["result"][name] = result_part(d, d.ticker.map(y).to_numpy(), name)
            print(line(name, r["result"][name]), flush=True)
        for name in NUMBERS:
            r["price"][name] = {str(h): price_part(g, name, h) for h in AHEAD}
            for h, v in r["price"][name].items():
                p, q, t = v["plain"], v["with_last_moves"], v["top_fifth_less_bottom_fifth_cents"]
                print(f"{name:10s} +{h}s n={v['windows']}/{v['moments']} cents per sd {p['cents_per_sd']:+.3f} [{p['range99_4'][0]:+.3f}, {p['range99_4'][1]:+.3f}] "
                      f"beyond last moves {q['cents_per_sd']:+.3f} [{q['range99_4'][0]:+.3f}, {q['range99_4'][1]:+.3f}] fifths {t['value']:+.2f} {np.round(t['range95'], 2)} "
                      f"to heavier side {v['moved_to_the_heavier_side']:.1f}% explained {100 * v['share_of_movement_explained']:.2f}%", flush=True)  # fmt: skip
        k = a.ticker.map(y).to_numpy()
        r["kalshi_right_per_mark"] = {str(v): [int((a.left == 60 * v).sum()), float(100 * np.mean((a.mid >= 0.5)[a.left == 60 * v] == (k == 1)[a.left == 60 * v]))] for v in MARKS}
        print(r["kalshi_right_per_mark"])
    (OUT / "look.json").write_text(json.dumps(R, indent=1) + "\n")


if __name__ == "__main__":
    dict(inputs=inputs, selftest=selftest, look=look)[sys.argv[1]]()
