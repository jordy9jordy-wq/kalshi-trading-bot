"""Round two, R14: long-run delta (bought by takers minus sold by takers, over 4 hours to 30 days). Rules in research/round_two_protocol.md.

    python -m research.lab.r14_delta base    # how often the plain delta is above zero, no result of a window is read
    python -m research.lab.r14_delta         # the four questions, writes results_data/r14_delta.json
    python -m research.lab.r14_delta check   # proof that nothing after the decision is used
    python -m research.lab.r14_delta open    # R14e and f: at the open, and is it delta at all; writes results_data/r14_open.json

It reads the candle table made by `r2_r4 fetch build` (Binance spot and futures, every minute since Jan 1 2021).
"""

from __future__ import annotations

import json
import sqlite3
import sys

import numpy as np

from . import data, models, round2, stats
from .paths import DATA, PRIMARY, RESULTS, SPLIT
from .r2_r4 import END, OUT, START, unix
from .r10_market import FROM_HERE, buys, held, minutes, score, taught
from .r13_flip import split
from .walk import FOLDS

HOUR, DAY = 60, 1440
SPANS = {"4h": 4 * HOUR, "12h": 12 * HOUR, "1d": DAY, "3d": 3 * DAY, "7d": 7 * DAY, "30d": 30 * DAY}
MARKETS = {"spot": "spot_BTC", "futures": "um_BTC"}
USUAL = 90 * DAY
LEARN, FIRST = unix(2025, 1, 1), START + 60 * (USUAL + SPANS["30d"])
PENALTY = 0.01  # of the number of windows learned from


def table() -> dict[str, np.ndarray]:
    z = np.load(OUT / "candles.npz")
    return {k: z[k] for m in MARKETS.values() for k in (f"{m}.v", f"{m}.tb")} | {k: z[f"spot_BTC.{k}"] for k in "ohlc"}


def over(x: np.ndarray, w: int) -> np.ndarray:
    """Sum of the last w values, not a number where there are fewer."""
    s = np.r_[0.0, np.cumsum(x)]
    return np.r_[np.full(w - 1, np.nan), s[w:] - s[:-w]]


def steps(x: np.ndarray) -> np.ndarray:
    """In steps of its own usual size: minus the average of the 90 days before, divided by their spread, at most 4."""
    ok = np.isfinite(x)
    a = np.where(ok, x, 0.0)
    n, m, q = over(ok.astype(float), USUAL), over(a, USUAL), over(a * a, USUAL)
    with np.errstate(invalid="ignore", divide="ignore"):
        m, q = m / n, q / n
        r = np.clip((x - m) / np.sqrt(np.maximum(q - m * m, 1e-18)), -4, 4)
    return np.where(n == USUAL, r, np.nan)


def readings(c: dict[str, np.ndarray]) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray], np.ndarray]:
    """One value a minute, known when that minute has closed: delta in steps, price moves in steps, and the plain 1-day delta in Bitcoin."""
    D, M, p = {}, {}, np.log(c["c"])
    for name, w in SPANS.items():
        M[name] = steps(np.r_[np.full(w, np.nan), p[w:] - p[:-w]])
        for market, key in MARKETS.items():
            v, tb = over(c[key + ".v"], w), over(c[key + ".tb"], w)
            D[f"{market}_{name}"] = steps((2 * tb - v) / np.maximum(v, 1e-9))
    plain = sum(over(2 * c[k + ".tb"] - c[k + ".v"], DAY) for k in MARKETS.values())
    return D, M, plain


def at(T: np.ndarray) -> np.ndarray:
    """The last minute that has closed at T."""
    return (T - START) // 60 - 1


def learn(c: dict, D: dict, M: dict) -> dict:
    """The straight model and the slopes, from the windows of 2021 to 2024; its score on Jan 2025 to Aug 2026."""
    T = np.arange(FIRST + 900, END - 900 + 1, 900)
    i, avg = at(T), (c["o"] + c["h"] + c["l"] + c["c"]) / 4
    y = np.where(avg[i + 15] >= avg[i], 1.0, -1.0)
    old = T + 900 <= LEARN
    slope = {}
    X = []
    for k, d in D.items():
        m = M[k.split("_")[1]][i]
        slope[k] = float(np.sum(d[i][old] * m[old]) / np.sum(m[old] ** 2))
        X += [d[i], d[i] - slope[k] * m]
    X = np.column_stack(X)
    names = [n for k in D for n in (k + ", with", k + ", against the price")]
    assert np.isfinite(X).all()
    mean, sd = X[old].mean(0), X[old].std(0)
    Z = (X - mean) / sd
    A = Z[old].T @ Z[old] + PENALTY * old.sum() * np.eye(Z.shape[1])
    coef = np.linalg.solve(A, Z[old].T @ y[old])
    m = dict(names=names, mean=mean, sd=sd, coef=coef, slope=slope)
    return m | dict(T=T, y=y, Z=Z, old=old, number=Z @ coef)


def number(m: dict, D: dict, M: dict, T: np.ndarray) -> np.ndarray:
    i = at(T)
    X = np.column_stack([v for k, d in D.items() for v in (d[i], d[i] - m["slope"][k] * M[k.split("_")[1]][i])])
    return (X - m["mean"]) / m["sd"] @ m["coef"]


def right(side: np.ndarray, y: np.ndarray, T: np.ndarray, level: float = 95) -> dict:
    c, w = (np.where(side >= 0, 1, -1) == y).astype(float), stats.Days(T, block=7)
    return dict(windows=len(y), weeks=len(w.u), right=100 * float(c.mean()), range=[100 * x for x in stats.rng(w.mean(c), level)])


def direction(m: dict) -> dict:
    """R14a"""
    new = ~m["old"]
    T, y, f = m["T"][new], m["y"][new], m["number"][new]
    sure = np.abs(f) >= np.quantile(np.abs(m["number"][m["old"]]), 0.9)
    R = dict(judge=right(f, y, T), surest_tenth=right(f[sure], y[sure], T[sure]), learned_from=right(m["number"][m["old"]], m["y"][m["old"]], m["T"][m["old"]]))
    R["always up"] = right(np.ones(len(y)), y, T)
    R["by half year"] = {k: right(f[q], y[q], T[q]) for k, q in (("2025 first half", T < unix(2025, 7, 1)), ("2025 second half", (T >= unix(2025, 7, 1)) & (T < unix(2026, 1, 1))), ("2026 to August", T >= unix(2026, 1, 1)))}
    way = np.sign(m["Z"][m["old"]].T @ m["y"][m["old"]])
    R["each alone, 99.8% range"] = {n: dict(way="follow" if way[j] > 0 else "fade") | right(m["Z"][new][:, j] * way[j], y, T, 99.8) for j, n in enumerate(m["names"])}
    return R


def main() -> None:
    c = table()
    D, M, plain = readings(c)
    m = learn(c, D, M)
    R: dict = {"R14a direction": direction(m)}
    print(json.dumps(R, indent=1), flush=True)

    d = data.load(PRIMARY)
    T = d["T"].astype(int)
    f, i = number(m, D, M, T), at(T)
    R["R14b beside Kalshi's price"] = {
        "the model's number": round2.evaluate("R14a", d["tick"], f[:, None], ["delta_long"], threads=3, note="long-run delta, one number"),
        "twelve readings": round2.evaluate("R14b", d["tick"], np.column_stack([v[i] for v in D.values()]), ["delta_" + k for k in D], threads=3, note="long-run delta, 4 hours to 30 days, spot and futures"),
    }
    r = buys(taught, True, 0.80)
    g, p = number(m, D, M, r["T"].astype(int)), plain[at(r["T"].astype(int))]
    R["R14c strategy two"] = {"with or against the model's number": split(r, np.sign(g) == r["side"]), "with or against the plain 1-day delta": split(r, np.sign(p) == r["side"])}

    side = np.where(plain[i] >= 0, 1, -1)
    R["R14d follow it"] = {}
    for name, s in (("the side of the plain 1-day delta", side), ("the other side, not a judge", -side)):
        pay = np.round(np.where(s == 1, d["ask"], 1 - d["bid"]), 4)
        b = dict(ok=(pay >= 0.01) & (pay <= 0.99), side=s, pay=pay, win=np.where(s == 1, d["y"] == 1, d["y"] == 0), close=d["close"])
        cheap = b | dict(ok=b["ok"] & (pay <= 0.5))
        R["R14d follow it"][name] = dict(all=score(held(b), b), at_50_cents_or_less=score(held(cheap), cheap))
    (RESULTS / "r14_delta.json").write_text(json.dumps(R, indent=1) + "\n")
    print(json.dumps({k: v for k, v in R.items() if k != "R14a direction"}, indent=1))


def opening() -> None:
    """R14e and R14f"""
    c = table()
    D, M, _ = readings(c)
    m = learn(c, D, M)
    with sqlite3.connect(DATA / "raw/k.db") as q:
        w = q.execute("select ticker,open_ts,close_ts,result from m where close_ts-open_ts=900 and close_ts<=? and result in ('yes','no') order by open_ts", (SPLIT,)).fetchall()
    K = minutes(DATA / "raw/k.db")
    rows = [(t, o, c_, r == "yes", *K[t][o + 60][:2]) for t, o, c_, r in w if t in K and None not in K[t].get(o + 60, (None,))[:2] and o >= FROM_HERE]
    tick, T, close, y, bid, ask = (np.array(x) for x in zip(*rows, strict=True))
    y, good = y.astype(float), (bid > 0) & (ask < 1) & (ask > bid) & (ask - bid <= 0.2)
    T, close, y, bid, ask = (x[good] for x in (T, close, y, bid, ask))
    f = number(m, D, M, T)
    X, names, p = np.column_stack([models.logit((bid + ask) / 2), f]), ["price", "delta"], {k: np.full(len(y), np.nan) for k in ("price", "both")}
    for a, b in FOLDS:
        tr, te = T < a - 86400, (T >= a) & (T < b)
        for k, cols in (("price", ["price"]), ("both", names)):
            fit = models.fit_ridge(X[tr], y[tr], names, cols, 0.02)
            p[k][te] = models.sigmoid(models.ridge_logit(fit, X[te], names))
    q = np.isfinite(p["price"])
    d, e = stats.Days(T[q]), stats.brier(p["both"][q], y[q]) - stats.brier(p["price"][q], y[q])
    limit = float(np.quantile(np.abs(m["number"][m["old"]]), 0.9))
    sure, side = np.abs(f) >= limit, np.where(f >= 0, 1, -1)
    R: dict = {"R14e 1, the number beside Kalshi's first price": dict(windows=int(q.sum()), error_e4=[1e4 * float(e.mean()), *(1e4 * x for x in stats.rng(d.mean(e)))], right={k: 100 * float(stats.correct(v[q], y[q]).mean()) for k, v in (("kalshi", (bid + ask) / 2), *p.items())})}
    for name, s in (("buy the number's side", side), ("the other side, not a judge", -side)):
        pay = np.round(np.where(s == 1, ask, 1 - bid), 4)
        b = dict(ok=sure & (pay >= 0.01) & (pay <= 0.80), side=s, pay=pay, win=np.where(s == 1, y == 1, y == 0), close=close)
        R["R14e 2, strongest tenth, " + name] = score(held(b), b) | dict(average_price=100 * float(pay[b["ok"]].mean()))
        every = b | dict(ok=(pay >= 0.01) & (pay <= 0.80))
        R["every window, not a judge, " + name] = score(held(every), every)
    R["by binance alone, strongest tenth of these windows"] = 100 * float(np.mean((side == np.where(y == 1, 1, -1))[sure]))

    i, old = at(m["T"]), m["old"]
    V = np.column_stack([x[i] for x in M.values()])
    V = (V - V[old].mean(0)) / V[old].std(0)
    hit = {}
    for k, Z in (("price moves alone", V), ("delta alone", m["Z"]), ("both", np.column_stack([V, m["Z"]]))):
        g = Z @ np.linalg.solve(Z[old].T @ Z[old] + PENALTY * old.sum() * np.eye(Z.shape[1]), Z[old].T @ m["y"][old])
        R["R14f " + k] = right(g[~old], m["y"][~old], m["T"][~old])
        top = np.abs(g) >= np.quantile(np.abs(g[old]), 0.9)
        R["R14f " + k]["surest_tenth"] = right(g[top & ~old], m["y"][top & ~old], m["T"][top & ~old])
        hit[k] = (np.where(g[~old] >= 0, 1, -1) == m["y"][~old]).astype(float)
    h, d = hit["both"] - hit["price moves alone"], stats.Days(m["T"][~old], block=7)
    R["R14f what delta adds to the moves, points"] = [100 * float(h.mean()), *(100 * x for x in stats.rng(d.mean(h)))]
    (RESULTS / "r14_open.json").write_text(json.dumps(R, indent=1) + "\n")
    print(json.dumps(R, indent=1))


def base() -> None:
    _, _, plain = readings(table())
    d = data.load(PRIMARY)
    i = at(np.arange(FIRST, END, 900))
    print("plain 1-day delta above zero: %.1f of 100 quarter hours since 2021, %.1f of 100 Kalshi windows" % (100 * np.mean(plain[i] >= 0), 100 * np.mean(plain[at(d["T"].astype(int))] >= 0)))


def check() -> None:
    """Every candle that opens at or after T is replaced by nonsense; the readings at T must not move. Spoiling one candle more must move them."""
    c = table()
    D, M, plain = readings(c)
    g = np.random.default_rng(14)
    still = moved = 0
    for T in g.choice(np.arange(FIRST + 900, END - 900, 300), 6, replace=False):
        for early in (0, 1):
            j = (int(T) - START) // 60 - early
            s = {k: np.r_[v[:j], v[j:] * g.uniform(0.5, 2, len(v) - j)] for k, v in c.items()}
            a, b, q = readings(s)
            i = at(np.array([T]))
            same = all(np.array_equal(x[k][i], z[k][i]) for x, z in ((D, a), (M, b)) for k in x) and plain[i] == q[i]
            still += same and not early
            moved += bool(early) and not same
    print("6 decision seconds: the same with everything after spoiled", still, "| changed when the last known candle is spoiled too", moved)


if __name__ == "__main__":
    dict(base=base, check=check, open=opening).get((sys.argv[1:] or [""])[0], main)()
