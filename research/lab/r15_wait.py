"""Round two, R15: is anything left of Kalshi's reward for waiting orders after the bad fills? Rules in research/round_two_protocol.md. Public data only.

    python -m research.lab.r15_wait fetch   # one-minute quotes and every trade of the rewarded Bitcoin price markets
    python -m research.lab.r15_wait         # what the fills cost, and the income from the books that r15_books wrote down
"""

from __future__ import annotations

import bisect
import json
import sqlite3
import sys
import time
import urllib.parse
from collections import defaultdict

import numpy as np

from .paths import RESULTS
from .r2_r5 import KALSHI, Pace, get
from .r15_books import STORE

SERIES, SIZE, OLD = "KXBTCPRICE", 100.0, 5  # contracts a side a day; the order's price is this many minutes old
TO = 1798696800  # Jan 1 2027 00:00 Central: trades and quotes before it


def fetch() -> None:
    c, pace = sqlite3.connect(STORE / "fills.db"), Pace(4)
    c.executescript("create table if not exists q(ticker text,ts int,bid real,ask real,primary key(ticker,ts)); create table if not exists t(id text primary key,ticker text,ts real,price real,n real,taker text); create table if not exists m(ticker text primary key,body text);")
    M = [m for s in ("open", "closed", "settled") for m in json.loads(get(f"{KALSHI}/markets?series_ticker={SERIES}&status={s}&limit=200", pace) or b'{"markets":[]}')["markets"]]
    value = lambda x, s: None if not x.get(s) or x[s].get("close_dollars", x[s].get("close")) is None else float(x[s].get("close_dollars", x[s].get("close")))  # noqa: E731
    for m in M:
        t, n = m["ticker"], [0, 0]
        c.execute("insert or replace into m values(?,?)", (t, json.dumps(m)))
        a = int(time.mktime(time.strptime(m["open_time"][:19], "%Y-%m-%dT%H:%M:%S")) - time.timezone)
        for s in range(a - a % 60, int(time.time()), 4800 * 60):
            b = json.loads(get(f"{KALSHI}/series/{SERIES}/markets/{t}/candlesticks?start_ts={s}&end_ts={s + 4800 * 60 - 60}&period_interval=1", pace) or b'{"candlesticks":[]}')["candlesticks"]
            n[0] += len(b)
            c.executemany("insert or replace into q values(?,?,?,?)", [(t, x["end_period_ts"], value(x, "yes_bid"), value(x, "yes_ask")) for x in b])
        cur = ""
        while True:
            d = json.loads(get(f"{KALSHI}/markets/trades?ticker={t}&limit=1000" + (f"&cursor={urllib.parse.quote(cur)}" if cur else ""), pace) or b"{}")
            L = d.get("trades") or []
            n[1] += len(L)
            c.executemany("insert or ignore into t values(?,?,?,?,?,?)", [(x["trade_id"], t, np.datetime64(x["created_time"].rstrip("Z")).astype("datetime64[ms]").astype(float) / 1000, float(x["yes_price_dollars"]), float(x["count_fp"]), x["taker_side"]) for x in L])
            cur = d.get("cursor")
            if not cur or not L:
                break
        c.commit()
        print(t, m["open_time"], "quotes", n[0], "trades", n[1], flush=True)
    print("DONE", flush=True)


def at(T: list[int], V: list, s: float) -> float | None:
    """The last quote known at s."""
    i = bisect.bisect_right(T, s) - 1
    return None if i < 0 else V[i]


def fills(through: bool) -> list[tuple[int, str, str, float, float, float]]:
    """(day, market, side, contracts, price paid, worth 24 hours later). The order stands at the best bid of OLD minutes before; at most SIZE a side a day."""
    c, out = sqlite3.connect(STORE / "fills.db"), []
    with sqlite3.connect(f"file:{STORE / 'books.db'}?mode=ro", uri=True) as b:
        paid = [t for (t,) in b.execute("select distinct ticker from program where ticker like ?", (SERIES + "%",))]  # only the markets that pay a reward
    for t in sorted(paid):
        Q = c.execute("select ts,bid,ask from q where ticker=? and bid is not null and ask is not null and bid>0 and ask<1 order by ts", (t,)).fetchall()
        if not Q:
            continue
        T, bid, ask = [x[0] for x in Q], [x[1] for x in Q], [x[2] for x in Q]
        mid, left = [(a + b) / 2 for a, b in zip(bid, ask, strict=True)], defaultdict(lambda: SIZE)
        hits = [(s, p, n) for s, p, n in c.execute("select ts,price,n from t where ticker=? order by ts", (t,))]
        E = sorted([(s, 0, p, n) for s, p, n in hits] + [(float(s), 1, 0.0, 0.0) for s in T])  # trades, and the minute ends where the other side may stand at or through the order
        for s, kind, p, n in E:
            b, a = at(T, bid, s - 60 * OLD), at(T, ask, s - 60 * OLD)
            if b is None or s > TO - 86400:
                continue
            day = int((s - 21600) // 86400)
            for side, mine, price in (("yes", b, p), ("no", 1 - a, 1 - p)):
                if kind == 1:
                    now = at(T, ask, s) if side == "yes" else 1 - at(T, bid, s)
                    hit, n = now <= mine + 1e-9, SIZE
                else:
                    hit = price < mine - 1e-9 if through else price <= mine + 1e-9
                k = min(n, left[day, side]) if hit else 0.0
                if k > 0:
                    left[day, side] -= k
                    later = at(T, mid, s + 86400)
                    out.append((day, t, side, k, mine, later if side == "yes" else 1 - later))
    return out


def income() -> dict[int, dict[str, float]]:
    """Dollars a day of SIZE more contracts at the reference price on both sides, by day and market, from the books written down."""
    c = sqlite3.connect(f"file:{STORE / 'books.db'}?mode=ro", uri=True)
    P = defaultdict(list)
    for t, b in c.execute("select ticker,body from program"):
        x = json.loads(b)
        s, e = (np.datetime64(x[k].rstrip("Z")).astype("datetime64[s]").astype(int) for k in ("start_date", "end_date"))
        P[t].append((s, e, x["period_reward"] / 1e4 / ((e - s) / 86400), float(x["target_size_fp"]), x["discount_factor_bps"] / 1e4))
    books, n, out = defaultdict(dict), defaultdict(set), defaultdict(lambda: defaultdict(float))
    for ts, t, side, L in c.execute("select ts,ticker,side,levels from book where ticker like ?", (SERIES + "%",)):
        books[ts, t][side] = json.loads(L)
        n[(ts - 21600) // 86400].add(ts)
    for (ts, t), B in books.items():
        p = next((x for x in P[t] if x[0] <= ts < x[1]), None)
        if p is None or len(B) < 2:
            continue
        share = 0.0
        for L in B.values():
            total, ref, Q = 0.0, None, []
            for price, size in L:
                total += size
                Q.append((price, size))
                if ref is None and total >= p[3] / 5:
                    ref = price
                if total >= p[3]:
                    break
            if total < p[3]:
                share = 0.0
                break
            share += SIZE / (SIZE + sum(p[4] ** max(ref - price, 0) * size for price, size in Q))
        day = (ts - 21600) // 86400
        out[day][t] += p[2] * share / 2 / len(n[day])
    return out


def main() -> None:
    out, rng = {}, np.random.default_rng(15)
    for name, through in (("cautious", True), ("hopeful", False)):
        F = fills(through)
        days = sorted({x[0] for x in F})
        every = np.array([sum(k * (later - paid) for d, _, _, k, paid, later in F if d == day) for day in range(min(days), max(days) + 1)]) if F else np.zeros(1)
        draw = every[rng.integers(0, len(every), (4000, len(every)))].mean(1)
        n = sum(x[3] for x in F)
        out[name] = dict(days=len(every), contracts=n, cents_a_contract=100 * every.sum() / max(n, 1), dollars_a_day=float(every.mean()), range=np.percentile(draw, [2.5, 97.5]).tolist(), worst_day=float(every.min()), dollars_put_in_a_day=sum(k * paid for _, _, _, k, paid, _ in F) / len(every), markets=len({x[1] for x in F}))
    I = income()
    out["income"] = {str(d): dict(all=sum(v.values()), by_market=dict(v)) for d, v in I.items()}
    (RESULTS / "r15_wait.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    fetch() if sys.argv[1:] == ["fetch"] else main()
