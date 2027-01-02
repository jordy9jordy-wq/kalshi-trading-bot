"""Round two, R13: does the flip reading of a choppy window make strategy two better? Rules in research/round_two_protocol.md.

    python -m research.lab.r13_flip build   # the bot's inputs on Coinbase's prices with 5 and 3 minutes left, LAB_DATA/out/r13_*.npz
    python -m research.lab.r13_flip         # the three questions, writes results_data/r13_flip.json

The reading is the flip gauge's: a flip is another side ahead at the end of a minute, by Kalshi's middle price.
"""

from __future__ import annotations

import json
import sys

import numpy as np

from src.strategy import value_hold as V

from . import data, live, models, stats
from .parity import NEED, quotes, tape
from .paths import DATA, RESULTS
from .r10_market import buys, held, look, minutes, score, taught
from .walk import FOLDS

LATE = (5, 3)
PLAIN = ["flips", "started", "ahead_for", "ahead_share"]


def read(ends: list[tuple[float | None, float | None]], gap: float = 1.0) -> dict[str, float]:
    """(YES bid, YES ask) at the end of each finished minute, oldest first. Sides: 1 = YES, -1 = NO. At exactly 50 the side before stays. gap: a minute
    with more between buyer and seller does not count (the owner's flip gauge takes 5 cents)."""
    s = [1 if m > 0 else -1 for b, a in ends if b is not None and a is not None and a - b <= gap + 1e-9 and (m := round(b + a - 1, 6)) != 0]
    turn = [i for i in range(1, len(s)) if s[i] != s[i - 1]]
    now = s[-1] if s else 0
    run = len(s) - turn[-1] if turn else len(s)
    return dict(flips=len(turn), started=s[turn[0] - 1] if turn else 0, now=now, ahead_for=now * run, ahead_share=sum(s) / len(s) if s else 0)


def readings(ticks: np.ndarray, T: np.ndarray, close: np.ndarray, K: dict) -> dict[str, np.ndarray]:
    rows = []
    for t, now, c in zip(ticks, T, close, strict=True):
        k = K[str(t)]
        rows.append(read([k[s][:2] for s in range(int(c) - 840, int(now) + 1, 60) if s in k]))
    return {n: np.array([r[n] for r in rows], float) for n in rows[0]}


def build() -> None:
    K, P = tape()
    for m in LATE:
        d, keep, X = data.load(m), [], []
        for f in sorted((DATA / "raw/cbday").glob("*.npz")):
            z = np.load(f)
            last, s = z["last"], int(z["start"])
            i = np.maximum.accumulate(np.where(np.isfinite(last), np.arange(len(last)), 0))
            price, hole = last[i], np.arange(len(last)) - i
            for k in np.flatnonzero((d["T"] >= s + 4500) & (d["T"] < s + 90900)):
                T, opened = int(d["T"][k]), int(d["close"][k]) - 900
                a, b = T - NEED - s, T - s
                if V.no_holes(hole[a:b], NEED - (T - opened)):
                    x = V.inputs(T, opened, price[a:b], quotes(K, str(d["tick"][k]), T), P)
                    keep.append(k)
                    X.append([x[n] for n in live.LIVE])
        np.savez_compressed(DATA / f"out/r13_{m}.npz", k=np.array(keep), X=np.array(X))
        print(m, "minutes left:", len(keep), "of", len(d["T"]), "older windows", flush=True)


def load(m: int) -> tuple[dict, np.ndarray]:
    z = np.load(DATA / f"out/{'r13' if m in LATE else 'taught'}_{m}.npz")
    o = np.argsort(z["k"])
    d, k = data.load(m), z["k"][o]
    return {c: d[c][k] for c in ("tick", "T", "close", "bid", "ask", "mid", "y")}, z["X"][o]


def fit(X: np.ndarray, y: np.ndarray, names: list[str], more: list[str]) -> dict:
    return dict(name="live-1", parts=[models.fit_ridge(X, y, names, live.LIVE + more, 0.003), models.fit_ridge(X, y, names, [*models.BASE, *more], 100.0)])


def walk(X: np.ndarray, y: np.ndarray, T: np.ndarray, names: list[str], more: list[str]) -> np.ndarray:
    p = np.full(len(y), np.nan)
    for a, b in FOLDS:
        tr, te = T < a - 86400, (T >= a) & (T < b)
        p[te] = models.predict(fit(X[tr], y[tr], names, more), X[te], names)
    return p


def forecast(K: dict) -> dict:
    """R13a"""
    R, errors, when = {}, {"plain": [], "with price": []}, []
    for m in live.LOOKS:
        d, X = load(m)
        r = readings(d["tick"], d["T"], d["close"], K)
        choppy = (r["flips"] >= 2).astype(float)
        names = live.LIVE + PLAIN + ["choppy", "choppy_price"]
        X = np.column_stack([X, *(r[n] for n in PLAIN), choppy, choppy * X[:, live.LIVE.index("k_logit")]])
        p = {k: walk(X, d["y"], d["T"], names, more) for k, more in (("now", []), ("plain", PLAIN), ("with price", PLAIN + ["choppy", "choppy_price"]))}
        q = np.isfinite(p["now"])
        old = np.load(DATA / f"out/taught_walk_{m}.npz")
        if not (np.array_equal(old["tick"], d["tick"][q]) and np.allclose(old["V1"], p["now"][q], atol=1e-6)):
            raise SystemExit("this is not the bot's forecast")
        y, w = d["y"][q], stats.Days(d["T"][q])
        when.append(d["T"][q])
        R[m] = dict(windows=int(q.sum()), choppy=int(choppy[q].sum()), right={k: 100 * float(stats.correct(v[q], y).mean()) for k, v in p.items()})
        for k in errors:
            e = stats.brier(p[k][q], y) - stats.brier(p["now"][q], y)
            errors[k].append(e)
            R[m]["error " + k] = [1e4 * float(e.mean()), *(1e4 * x for x in stats.rng(w.mean(e)))]
    w = stats.Days(np.concatenate(when))
    for k, e in errors.items():
        e = np.concatenate(e)
        R["both together, " + k] = [1e4 * float(e.mean()), *(1e4 * x for x in stats.rng(w.mean(e)))]
    return R


def split(r: dict, part: np.ndarray) -> dict:
    """The buys in two groups, and the difference between them with its range (days drawn again)."""
    net, w = held(r), stats.Days(r["close"] - 900)
    one = lambda ok: w.sums(np.where(ok, net, 0)) / np.maximum(w.sums(ok.astype(float)), 1)  # noqa: E731
    a, b = r["ok"] & part, r["ok"] & ~part
    if not (a.any() and b.any()):
        return dict(yes=score(net, r | dict(ok=a)), no=score(net, r | dict(ok=b)))
    return dict(yes=score(net, r | dict(ok=a)), no=score(net, r | dict(ok=b)), difference=[100 * float(net[a].mean() - net[b].mean()), *(100 * x for x in stats.rng(one(a) - one(b)))])


def filters(K: dict) -> dict:
    """R13b"""
    r = buys(taught, True, 0.80)
    g = readings(r["tick"], r["T"], r["close"], K)
    choppy = g["flips"] >= 2
    left = np.round((r["close"] - r["T"]) / 60).astype(int)
    warm = np.array([gauge(p, n) for p, n in zip(np.clip(np.where(r["ok"], r["pay"] - r["gap"] / 2, 0.5), 0.501, 0.99), left, strict=True)])
    out = dict(all=score(held(r), r), choppy=split(r, choppy))
    out["choppy, bought side is where it started"] = split(r | dict(ok=r["ok"] & choppy), g["started"] == r["side"])
    out["gauge cool (under 20)"] = split(r, warm < 0.20)
    out["gauge warm (35 or more)"] = split(r, warm >= 0.35)
    out["by flips"] = {str(n): score(held(r), r | dict(ok=r["ok"] & (np.minimum(g["flips"], 4) == n))) for n in range(5)}
    return out


def gauge(ahead: float, left: int) -> float:
    """The flip gauge's own formula and numbers (the owner's flip gauge, fixed Dec 31 2026)."""
    a, b, c = (GAUGE[k][left - 1] for k in "abc")
    x = float(models.logit(np.array(ahead)))
    if c > 0:
        x = min(x, -b / (2 * c))
    return 1 / (1 + np.exp(-(a + b * x + c * x * x)))


GAUGE = dict(
    a=[-0.10784, 0.28653, 0.495, 0.7322, 0.85165, 1.04022, 1.15735, 1.20812, 1.24079, 1.29857, 1.40201, 1.46144, 1.52537],
    b=[-0.90473, -1.02548, -1.08973, -1.29486, -1.38806, -1.54495, -1.68466, -1.773, -1.80592, -1.77093, -1.90544, -2.06065, -2.09139],
    c=[-0.03845, -0.01129, -0.00989, 0.01683, 0.04302, 0.07015, 0.10187, 0.13332, 0.14594, 0.10161, 0.16616, 0.23836, 0.24922],
)  # fmt: skip


def third(K: dict) -> dict:
    """R13c: one more look, in windows without a buy so far."""
    first = buys(taught, True, 0.80)
    bought = set(first["tick"][first["ok"]].tolist())
    R = {}
    for m in LATE:
        d, X = load(m)
        p = walk(X, d["y"], d["T"], live.LIVE, [])
        q = np.isfinite(p)
        d = {k: v[q] for k, v in d.items()} | dict(p=p[q])
        r = look(d, True, 0.80) | dict(tick=d["tick"], close=d["close"], T=d["T"])
        r["ok"] = r["ok"] & ~np.isin(d["tick"], list(bought))
        g = readings(d["tick"], d["T"], d["close"], K)
        w, e = stats.Days(d["T"]), stats.brier(d["p"], d["y"]) - stats.brier(d["mid"], d["y"])
        every = r | dict(ok=(r["pay"] <= 0.80) & (r["pay"] >= 0.01) & (d["bid"] + d["ask"] != 1) & (g["flips"] >= 2) & ~np.isin(d["tick"], list(bought)))
        R[m] = dict(windows=int(q.sum()), error_against_kalshi=[1e4 * float(e.mean()), *(1e4 * x for x in stats.rng(w.mean(e)))], choppy=split(r, g["flips"] >= 2), all=score(held(r), r)) | {"every favorite at 80 cents or less in choppy windows": score(held(every), every)}
    return R


def main() -> None:
    K = minutes(DATA / "raw/k.db")
    R = {"R13a forecast": forecast(K), "R13b filter": filters(K), "R13c third look": third(K)}
    (RESULTS / "r13_flip.json").write_text(json.dumps(R, indent=1) + "\n")
    print(json.dumps(R, indent=1))


if __name__ == "__main__":
    build() if sys.argv[1:] == ["build"] else main()
