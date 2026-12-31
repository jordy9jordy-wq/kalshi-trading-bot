"""Round two, idea R8c: the setups from 16 trading books as votes on the forecast. Rules in research/round_two_protocol.md, section "R8 and R9".

    python -m research.lab.r8_books votes    # what every setup says 10 minutes before the close, one row per window
    python -m research.lab.r8_books check    # nothing after the decision second moves a vote, and two checks of how the votes are made
    python -m research.lab.r8_books table    # each setup against Kalshi's price on the 11,624 scored windows
    python -m research.lab.r8_books test     # the one version of the protocol, scored by round2.evaluate

The setups are the 187 of the books work of Dec 24 2026, run as they were written then: same code, same numbers, nothing tuned.
Their code is not in this repo; it is copied to CODE and runs from there. Each says +1 (up), -1 (down) or 0 for every finished minute of a window.
Here only one minute counts: the 5th, 10 minutes before the close. The books' stay-out rules do not vote.
Candles: Binance spot BTCUSDT, one minute, from the r4 table. The setups were scored on Coinbase candles before.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import sys
import types
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from pathlib import Path

import numpy as np
from scipy.stats import t as student

from . import data, stats
from .paths import DATA, PRIMARY, SPLIT
from .walk import FOLDS, month

DIR = DATA / "r2/r8c"
CODE = DIR / "code"
CANDLES, CANDLES_FROM = DATA / "r2/r4/candles.npz", 1609459200  # Jan 1 2021
FROM = 1765152000  # Dec 8 2025: where the record of the books work began. One author's three-step count starts there and never shifts
GROUPS = ("crabel", "elder", "nison_williams", "others", "notes")
FAMILIES = [*(f"books_{g}" for g in GROUPS), "books_all"]
DROPPED: dict[str, str] = {
    "others/angell-two-trends": "a candle after the decision second changed its vote",
    "others/lag-one-correlation": "a candle after the decision second changed its vote",
}
ENOUGH = 100  # votes a setup needs to be named among the best or worst, the same floor as in the books work


def candles() -> dict[str, np.ndarray]:
    z, i = np.load(CANDLES), (FROM - CANDLES_FROM) // 60
    M = {b: z[f"spot_BTC.{a}"][i:] for a, b in zip("ohlcv", ("open", "high", "low", "close", "volume"), strict=True)}
    return {"time": FROM + 60 * np.arange(len(M["open"]))} | M


@cache
def books() -> tuple[types.ModuleType, dict[str, object]]:
    """The test bench and every setup. The bench asks a module "base" for its candle file; here it always gets its candles handed in."""
    sys.modules["base"] = types.ModuleType("base")
    sys.modules["base"].btc = lambda: None
    sys.path[:0] = [str(CODE), str(CODE / "sig")]
    bench = importlib.import_module("booklab")
    return bench, {f"{g}/{s['id']}": s["fn"] for g in GROUPS for s in importlib.import_module(g).SETUPS}


def leans(M: dict[str, np.ndarray], close: np.ndarray, seconds: int = 60 * PRIMARY, more: dict | None = None) -> np.ndarray:
    """Windows x setups. `close` must go up. Every setup sees the same candles and says one number per window."""
    bench, F = books()
    E = bench.Env(close.astype(int), np.full(len(close), seconds), M)
    V = np.stack([np.asarray(f(E)) for f in (F | (more or {})).values()], 1)
    assert V.shape[0] == len(close) and np.isin(V, (-1, 0, 1)).all()
    return V.astype(np.int8)


def votes() -> None:
    d = data.load(PRIMARY)
    o = np.argsort(d["close"])
    V = np.zeros((len(o), len(books()[1])), np.int8)
    V[o] = leans(candles(), d["close"][o])
    names = np.array(list(books()[1]))
    use = ~np.isin(names, list(DROPPED))
    F = families(V[:, use], names[use])
    np.savez_compressed(DIR / "votes.npz", tick=d["tick"], names=names[use], V=V[:, use], families=np.array(FAMILIES), F=F)
    said = (V[:, use] != 0).sum(0)
    print("windows", len(o), "setups", int(use.sum()), "dropped", list(DROPPED), "never speak at this minute", int((said == 0).sum()), "under", ENOUGH, "votes", int((said < ENOUGH).sum()))
    for j, n in enumerate(FAMILIES):
        print(f"{n:22s} sum of leans, percentiles 1 25 50 75 99: {np.percentile(F[:, j], [1, 25, 50, 75, 99])}  speaks in {100 * np.mean(F[:, j] != 0):.1f}% of windows")


def families(V: np.ndarray, names: np.ndarray) -> np.ndarray:
    g = np.array([n.split("/")[0] for n in names])
    F = [V[:, g == k].sum(1, dtype=int) for k in GROUPS]
    return np.stack([*F, sum(F)], 1)


def saved() -> tuple[dict, np.ndarray, np.ndarray, np.ndarray]:
    d, z = data.load(PRIMARY), np.load(DIR / "votes.npz")
    assert (z["tick"] == d["tick"]).all() and d["close"].max() <= SPLIT
    return d, z["names"], z["V"], z["F"]


def spoil(M: dict[str, np.ndarray], T: int, seed: int) -> dict[str, np.ndarray]:
    """Every candle that closes after T becomes another market, a wild one, for one day. What would come later is cut off."""
    g, j = np.random.default_rng(seed), int((T - FROM) // 60)
    N = {k: v[: j + 1440].copy() for k, v in M.items()}
    m = len(N["time"]) - j
    c = N["close"][j - 1] * np.exp(np.cumsum(g.normal(0, 0.003, m)) + g.choice([-1, 1]) * 0.01)
    o = c * np.exp(g.normal(0, 0.002, m))
    N["open"][j:], N["close"][j:], N["volume"][j:] = o, c, g.exponential(200, m)
    N["high"][j:], N["low"][j:] = np.maximum(o, c) * (1 + abs(g.normal(0, 0.002, m))), np.minimum(o, c) * (1 - abs(g.normal(0, 0.002, m)))
    return N


def cheat(E: object) -> np.ndarray:
    """A setup that looks one candle ahead. The check must catch it."""
    return np.where(E.path_c[E.w, E.k] >= E.px, 1, -1)


def one_cut(a: tuple[int, int]) -> tuple[np.ndarray, int]:
    """Votes of this window and of all before it, with a spoiled future: how many differ from the true ones, for each setup."""
    i, seed = a
    M, close = candles(), np.sort(data.load(PRIMARY)["close"])[: i + 1]
    j = int((close[-1] - 60 * PRIMARY - FROM) // 60)
    N = spoil(M, int(close[-1]) - 60 * PRIMARY, seed)
    assert all((N[k][:j] == M[k][:j]).all() for k in M) and all((N[k][j:] != M[k][j : len(N[k])]).all() for k in ("open", "high", "low", "close", "volume"))
    extra = {"cheat": cheat}
    return (leans(N, close, more=extra) != np.load(DIR / "true.npy", mmap_mode="r")[: i + 1]).sum(0), i + 1


def check(cuts: int = 300) -> None:
    """No results are read here."""
    M, close, names = candles(), np.sort(data.load(PRIMARY)["close"]), np.array([*books()[1], "cheat"])
    true = leans(M, close, more={"cheat": cheat})
    np.save(DIR / "true.npy", true)
    pick = np.sort(np.random.default_rng(8).choice(len(close), cuts, replace=False))
    with ProcessPoolExecutor(2) as X:
        got = list(X.map(one_cut, [(int(i), k) for k, i in enumerate(pick)]))
    changed, tries = np.stack([g[0] for g in got]), sum(g[1] for g in got)
    bad = {str(n): int(c) for n, c in zip(names, changed.sum(0), strict=True) if c}
    assert "cheat" in bad
    print(f"{cuts} random decisions, every candle after them spoiled, {tries} votes of each setup compared. Setups with a changed vote: {bad}")
    five = np.repeat(close, 5)
    whole = leans(M, five, np.tile(60 * np.arange(14, 9, -1), len(close)))[4::5]
    print("votes that differ when a window's five minutes are run together:", int((whole != true[:, :-1]).sum()))
    late = {k: v[(1767225600 - FROM) // 60 :] for k, v in M.items()}
    share = (leans(late, close) != true[:, :-1]).mean(0)
    print("history from Jan 1 2026 instead of Dec 8 2025, share of windows with another vote:", {str(n): round(float(s), 4) for n, s in zip(names, share, strict=False) if s})
    v = np.load(DIR / "votes.npz")
    use = np.isin(names[:-1], v["names"])
    o = np.argsort(data.load(PRIMARY)["close"])
    assert (v["V"][o] == true[:, :-1][:, use]).all() and not set(bad) & set(v["names"])
    (DIR / "check.json").write_text(json.dumps(dict(cuts=cuts, votes_compared=tries, changed=bad), indent=1) + "\n")
    print("the saved votes are these votes, and no setup that failed is among them")


def compare(v: np.ndarray, y: np.ndarray, mid: np.ndarray, T: np.ndarray, w: stats.Days) -> dict:
    """A lean against Kalshi's price: how often its side won, minus what the price gave that side."""
    s, up = v != 0, v > 0
    n = int(s.sum())
    if not n:
        return dict(n=0)
    won, price = np.where(up, y == 1, y == 0).astype(float), np.where(up, mid, 1 - mid)
    g = (won - price) * s
    k = w.sums(s)
    draws = (w.sums(g)[k > 0]) / k[k > 0]
    half = [100 * float(g[h].sum() / s[h].sum()) if s[h].any() else None for h in (T < month(7), T >= month(7))]
    # the spread of the drawn days, but never less than what a right price alone would give; few days, wide tails
    wide, days = max(float(draws.std()), float(np.sqrt((price * (1 - price))[s].sum()) / n)), len(np.unique(T[s] // 86400))
    r = dict(n=n, right=100 * float(won[s].mean()), price=100 * float(price[s].mean()), diff=100 * float(g.sum() / n), up=float(up[s].mean()))
    lo, hi = (100 * x for x in stats.rng(draws))
    return r | dict(lo=lo, hi=hi, half1=half[0], half2=half[1], days=days, p=float(2 * student.sf(abs(g.sum() / n) / wide, days - 1)) if days > 1 else 1.0)


def discovery(p: np.ndarray) -> np.ndarray:
    """Benjamini-Hochberg: the false discovery rate at which each row would just pass."""
    o = np.argsort(p)
    q = np.minimum.accumulate((p[o] * len(p) / np.arange(1, len(p) + 1))[::-1])[::-1]
    return np.minimum(q, 1)[np.argsort(o)]


def table() -> None:
    d, names, V, F = saved()
    s = (d["T"] >= FOLDS[0][0]) & (d["T"] < FOLDS[-1][1])
    y, mid, T = d["y"][s], d["mid"][s], d["T"][s]
    w = stats.Days(T)
    R = [dict(name=str(n), **compare(v, y, mid, T, w)) for n, v in [*zip(names, V[s].T, strict=True), *zip(FAMILIES, F[s].T, strict=True)]]
    A = [r for r in R if r["n"]]
    for r, q in zip(A, discovery(np.array([r["p"] for r in A])), strict=True):
        r["q"] = float(q)
    (DIR / "table.json").write_text(json.dumps(dict(windows=int(s.sum()), days=len(w.u), counted=len(A), rows=R), indent=1) + "\n")
    print(int(s.sum()), "windows,", len(w.u), "days,", len(A), "rows counted,", len(R) - len(A), "never spoke:", [r["name"] for r in R if not r["n"]])
    f = lambda x: "    -" if x is None else f"{x:+5.1f}"  # noqa: E731
    for r in sorted(A, key=lambda r: (r["n"] >= ENOUGH, r["diff"]), reverse=True):
        print(f"{r['name']:46s} n {r['n']:5d} right {r['right']:5.1f} price {r['price']:5.1f} diff {f(r['diff'])} ({f(r['lo'])} to {f(r['hi'])}) halves {f(r['half1'])} {f(r['half2'])} p {r['p']:.4f} q {r['q']:.3f}")
    print("survive 5%:", [r["name"] for r in A if r["q"] <= 0.05])


def test() -> None:
    from .round2 import evaluate

    d, _, _, F = saved()
    r = evaluate("R8c", d["tick"], F, FAMILIES, threads=2, note="setups of 16 trading books, votes by family")
    print(json.dumps(r, indent=1))


def sha() -> None:
    """Fingerprints of this file, the books' code and the votes, noted before any result is looked at."""
    for f in (Path(__file__), *sorted(CODE.rglob("*.py")), DIR / "votes.npz"):
        print(hashlib.sha256(f.read_bytes()).hexdigest(), f.name)


if __name__ == "__main__":
    {"votes": votes, "check": check, "table": table, "test": test, "sha": sha}[sys.argv[1]]()
