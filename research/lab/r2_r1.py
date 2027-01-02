"""Round two, idea R1: Kalshi's own trades in the last 60 seconds before the decision second T (10 minutes before the close).

    python -m research.lab.r2_r1 fetch      # public trades of every older window, resumable, drawn in random order (seed 20261231)
    python -m research.lab.r2_r1 cover      # how much of it is there, and what the inputs look like (no results)
    python -m research.lab.r2_r1 check      # proof that nothing at or after T moves an input
    python -m research.lab.r2_r1 a|b|c      # one version through round2.evaluate; each is run once

Only windows of data.load(10) are touched: they close up to Aug 31 2026.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import sqlite3
import sys
import time

import numpy as np

from . import data
from .paths import DATA, PRIMARY, SPLIT

DIR = DATA / "r2/r1"
DB = DIR / "trades60.db"
URL = "https://api.elections.kalshi.com/trade-api/v2/historical/trades"
BACK, RATE, SEED = 60, 6.0, 20261231
# One public trade: microseconds from T (negative = before), YES price in 1/100 cent, contracts, taker bought YES
TRADE = np.dtype([("us", "<i8"), ("p", "<i4"), ("q", "<f8"), ("yes", "?")])


def windows() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Ticker, T, bid and ask at T of the older windows. Results are not passed on."""
    d = data.load(PRIMARY)
    assert d["close"].max() <= SPLIT
    return d["tick"], d["T"].astype(int), d["bid"], d["ask"]


def _pack(trades: list[dict], T: int) -> np.ndarray:
    t0 = dt.datetime.fromtimestamp(T, dt.UTC)
    rows = [
        (
            (dt.datetime.fromisoformat(x["created_time"]) - t0) // dt.timedelta(microseconds=1),
            round(float(x["yes_price_dollars"]) * 1e4),
            float(x["count_fp"]),
            x["taker_side"] == "yes",
        )
        for x in trades
        if not x["is_block_trade"]
    ]
    return np.array(rows, TRADE)


async def fetch() -> None:
    """Fill trades60.db. Windows come in one fixed random order, so a stop halfway leaves a random draw."""
    import aiohttp

    DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, isolation_level=None, timeout=60)
    db.execute("pragma journal_mode=wal")
    db.execute("create table if not exists w(ticker text primary key, T int, pages int, n int, trades blob)")
    have = {t for (t,) in db.execute("select ticker from w")}
    tick, T, _, _ = windows()
    todo = [(str(tick[i]), int(T[i])) for i in np.random.default_rng(SEED).permutation(len(T)) if str(tick[i]) not in have]
    turn, slot, again, start = asyncio.Lock(), [time.monotonic()], [0], time.time()
    queue, done = iter(todo), [0]

    async def ask(s: aiohttp.ClientSession, q: dict) -> dict:
        for k in range(12):
            async with turn:
                slot[0] = max(slot[0] + 1 / RATE, time.monotonic())
                wait = slot[0] - time.monotonic()
            await asyncio.sleep(wait)
            try:
                async with s.get(URL, params=q) as r:
                    if r.status == 200:
                        return await r.json()
            except (aiohttp.ClientError, TimeoutError):
                pass
            again[0] += 1
            await asyncio.sleep(min(0.5 * 1.6**k, 20))
        raise RuntimeError(f"gave up on {q['ticker']}")

    async def worker(s: aiohttp.ClientSession) -> None:
        for t, at in queue:
            got, q, pages = [], dict(ticker=t, min_ts=at - BACK, max_ts=at, limit=1000), 0
            while True:
                j = await ask(s, q)
                got += j["trades"]
                pages += 1
                if not j.get("cursor") or not j["trades"]:
                    break
                q["cursor"] = j["cursor"]
            a = _pack(got, at)
            db.execute("insert or replace into w values(?,?,?,?,?)", (t, at, pages, len(a), a.tobytes()))
            done[0] += 1
            if done[0] % 200 == 0:
                print(done[0], len(todo), round(time.time() - start), "again", again[0], flush=True)

    limit = aiohttp.ClientTimeout(total=30)
    async with aiohttp.ClientSession(trust_env=True, headers={"User-Agent": "candles"}, timeout=limit) as s:
        await asyncio.gather(*(worker(s) for _ in range(6)))
    print("DONE", db.execute("select count(*), sum(n), sum(pages) from w").fetchone(), "again", again[0], flush=True)


# The three versions, fixed on Dec 31 2026 before the first call of evaluate.
SMALL = ["r1_vw5", "r1_flow15", "r1_flow60", "r1_nflow60", "r1_big60"]
FULL = [
    *("r1_last", "r1_vw5", "r1_vw15", "r1_vw60"),
    *("r1_flow5", "r1_flow15", "r1_flow60", "r1_nflow15", "r1_nflow60", "r1_net60", "r1_big15", "r1_big60"),
    *("r1_speed5", "r1_speed15", "r1_move60", "r1_impact60", "r1_absorb60", "r1_edge_net", "r1_edge_any"),
]
CROSS = ["r1_absorb60", "r1_big_small60", "r1_agree15"]
VERSIONS = dict(
    a=(SMALL, "small set: price of the last 5 s against the quote, taker buying minus selling, the same in number and for big orders"),
    b=(FULL, "full set of trade inputs"),
    c=(CROSS, "interactions: buying the price did not follow, big against small orders, buying towards the Binance fair value"),
)
BIG, LITTLE = 500, 100  # contracts in one taker order: 4% of the orders are big, 81% little


def _logit(p: float) -> float:
    p = min(max(p, 0.005), 0.995)
    return float(np.log(p / (1 - p)))


def inputs(trades: np.ndarray, mid: float, fv_gap: float) -> dict[str, float]:
    """All inputs of one window. Plus = towards YES. Trades at or after T (us >= 0) are dropped first."""
    a = trades[(trades["us"] < 0) & (trades["us"] >= -BACK * 1_000_000)]
    a = a[np.argsort(a["us"], kind="stable")]
    # Fills with the same microsecond and side are one taker order
    first = np.r_[0, np.flatnonzero((np.diff(a["us"]) != 0) | (a["yes"][1:] != a["yes"][:-1])) + 1]
    sec, q = a["us"][first] / 1e6, np.add.reduceat(a["q"], first)
    price = np.add.reduceat(a["p"] / 1e4 * a["q"], first) / q
    sign = np.where(a["yes"][first], 1.0, -1.0)
    k, last, n60, v60 = _logit(mid), _logit(price[-1]), len(q), q.sum()

    def share(use: np.ndarray, ground: float = 100) -> float:
        """Contracts bought minus sold by takers, over all of them; `ground` damps a handful of contracts."""
        return float((sign * q)[use].sum() / (q[use].sum() + ground))

    f: dict[str, float] = dict(r1_last=last - k)
    for w in (5, 15, 60):
        u = sec >= -w
        f[f"r1_vw{w}"] = _logit((price * q)[u].sum() / q[u].sum()) - k if u.any() else last - k
        f[f"r1_flow{w}"] = share(u)
        if w > 5:
            f[f"r1_nflow{w}"] = float(sign[u].sum() / (u.sum() + 5))
            f[f"r1_big{w}"] = float((sign * q)[u & (q >= BIG)].sum() / (q[u].sum() + 100))
        if w < 60:
            f[f"r1_speed{w}"] = float(np.log((u.sum() + 1) / (n60 * w / 60 + 1)))
    net = float((sign * q).sum())
    move = last - _logit(price[0])
    f["r1_net60"] = float(np.sign(net) * np.log1p(abs(net) / 1000))
    f["r1_move60"] = move
    f["r1_impact60"] = move / float(np.sqrt(v60 / 1000 + 1))
    f["r1_absorb60"] = f["r1_flow60"] - float(np.tanh(move / 0.2))
    top, low = a["q"][a["p"] == a["p"].max()].sum() / v60, a["q"][a["p"] == a["p"].min()].sum() / v60
    f["r1_edge_net"], f["r1_edge_any"] = float(top - low), float(min(top + low, 1))
    f["r1_big_small60"] = share(q >= BIG) - share(q < LITTLE)
    towards = max(0.0, f["r1_flow15"] * float(np.sign(fv_gap)))
    f["r1_agree15"] = towards * float(np.clip(fv_gap, -1, 1))
    return f


def table(spoil: str = "") -> tuple[np.ndarray, np.ndarray, list[str]]:
    """Every fetched window with its inputs. `spoil` replaces the future (or, as a counter-test, the last 5 seconds) by nonsense."""
    d = data.load(PRIMARY)
    gap = dict(zip(d["tick"].tolist(), d["X"][:, d["names"].index("fv_gap")], strict=True))
    mid = dict(zip(d["tick"].tolist(), d["mid"], strict=True))
    g, ticks, rows = np.random.default_rng(3), [], []
    with sqlite3.connect(DB) as db:
        for t, blob in db.execute("select ticker, trades from w where n > 0 order by T"):
            a = np.frombuffer(blob, TRADE)
            if spoil:
                lo, hi = (0, 60_000_000) if spoil == "after" else (-5_000_000, 0)
                fake = np.zeros(300, TRADE)
                fake["us"], fake["p"] = g.integers(lo, hi, 300), g.integers(1, 10_000, 300)
                fake["q"], fake["yes"] = g.exponential(5000, 300), g.random(300) < 0.5
                a = np.concatenate([a[a["us"] < 0], fake])
            ticks.append(t)
            rows.append(inputs(a, mid[t], gap[t]))
    names = list(rows[0])
    F = np.array([[r[n] for n in names] for r in rows])
    assert np.isfinite(F).all()
    return np.array(ticks), F, names


def cover() -> None:
    """Coverage, the match with the minute candle, and the spread of each input."""
    tick, T, _, _ = windows()
    with sqlite3.connect(DB) as db, sqlite3.connect(DATA / "raw/k.db") as k:
        w = {t: (n, np.frombuffer(b, TRADE)) for t, n, b in db.execute("select ticker, n, trades from w")}
        off = []
        for t, at in zip(tick.tolist(), T.tolist(), strict=True):
            if t in w:
                (v,) = k.execute("select vol from k where ticker=? and end_ts=? and end_ts<=?", (t, at, SPLIT)).fetchone()
                a = w[t][1]
                off.append(abs(a["q"][a["us"] < 0].sum() - (v or 0)) / max(v or 0, 1))
    print("windows", len(tick), "fetched", len(w), "without a trade", sum(n == 0 for n, _ in w.values()))
    print("trades", sum(n for n, _ in w.values()), "contracts equal the candle of the minute before T in", np.mean(np.array(off) < 1e-6))
    _, F, names = table()
    for n, x in zip(names, F.T, strict=True):
        print(f"{n:15s} mean {x.mean():+.3f} sd {x.std():.3f} 1/50/99% {np.round(np.percentile(x, [1, 50, 99]), 3)}")


def check() -> None:
    """Nonsense trades at and after T must change nothing; nonsense in the last 5 seconds must change nearly every row."""
    _, F, _ = table()
    for spoil in ("after", "before"):
        _, G, _ = table(spoil)
        print(f"nonsense {spoil} T: rows that changed {np.mean((F != G).any(1)):.4f} of {len(F)}")


def score(v: str) -> None:
    from .round2 import OUT, evaluate

    assert not (OUT / f"R1{v}.json").exists(), "already scored: each version is looked at once"
    cols, note = VERSIONS[v]
    tick, F, names = table()
    r = evaluate(f"R1{v}", tick, F[:, [names.index(c) for c in cols]], cols, threads=1, note=note)
    for k, x in r.items():
        print(k, x)


if __name__ == "__main__":
    what = sys.argv[1]
    if what == "fetch":
        asyncio.run(fetch())
    elif what in VERSIONS:
        score(what)
    else:
        dict(cover=cover, check=check)[what]()
