"""Round two, R14g: the delta rule of R14e on windows it never touched. Rules in research/round_two_protocol.md.

    python -m research.lab.r14_last fetch   # Binance minutes of ETH, SOL and XRP; then only the Kalshi windows the rule picks (public data)
    python -m research.lab.r14_last         # one number, writes results_data/r14_last.json
"""

from __future__ import annotations

import json
import sqlite3
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import r2_r4
from .paths import DATA, RESULTS, SPLIT
from .r2_r5 import KALSHI, Pace, get
from .r10_market import EARLY, FROM_HERE, held, minutes, score
from .r14_delta import learn, number, readings, table

COINS = ("ETH", "SOL", "XRP")
STORE = DATA / "r2/r14"
CAP = 0.80


def coin(name: str) -> dict[str, np.ndarray]:
    """The same table as Bitcoin's, filled with this coin's spot and futures minutes."""
    spot, fut = r2_r4.candles(f"spot_{name}"), r2_r4.candles(f"um_{name}")
    return {"spot_BTC.v": spot["v"], "spot_BTC.tb": spot["tb"], "um_BTC.v": fut["v"], "um_BTC.tb": fut["tb"]} | {k: spot[k] for k in "ohlc"}


def rule() -> tuple[dict, float]:
    c = table()
    D, M, _ = readings(c)
    m = learn(c, D, M)
    return m | dict(D=D, M=M), float(np.quantile(np.abs(m["number"][m["old"]]), 0.9))


def windows() -> list[tuple[str, int, int]]:
    with sqlite3.connect(DATA / "raw/k.db") as q:
        return q.execute("select ticker,open_ts,close_ts from m where close_ts-open_ts=900 and open_ts>=? and close_ts<=? order by open_ts", (FROM_HERE, SPLIT)).fetchall()


def picks(m: dict, limit: float, name: str) -> dict:
    """The windows of this coin where its number is in the strongest tenth, and the side."""
    D, M, _ = readings(coin(name))
    w = windows()
    T = np.array([x[1] for x in w])
    f = number(m, D, M, T)
    ok = np.abs(f) >= limit
    return dict(tick=np.array([x[0].replace("KXBTC15M", f"KX{name}15M") for x in w])[ok], T=T[ok], close=T[ok] + 900, side=np.where(f[ok] >= 0, 1, -1))


def fetch() -> None:
    for name in COINS:
        for key, path in ((f"spot_{name}", "spot"), (f"um_{name}", "futures/um")):
            for mo in pd.period_range("2025-11", "2026-08", freq="M"):
                f = r2_r4.OUT / "raw" / key / f"{mo}.zip"
                f.parent.mkdir(parents=True, exist_ok=True)
                if not f.exists():
                    u = f"{r2_r4.HOST}/{path}/monthly/klines/{name}USDT/1m/{name}USDT-1m-{mo}.zip"
                    f.write_bytes(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "candles"}), timeout=120).read())
    print("minutes of the coins are here", flush=True)
    m, limit = rule()
    STORE.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(STORE / "coins.db")
    c.executescript("create table if not exists k(ticker text,end_ts int,bc real,ac real,primary key(ticker,end_ts)); create table if not exists r(ticker text primary key,result text); create table if not exists done(ticker text primary key);")
    pace, t0 = Pace(5), time.time()
    for name in COINS:
        p = picks(m, limit, name)
        print(name, len(p["tick"]), "windows picked of", len(windows()), flush=True)
        have = {t for (t,) in c.execute("select ticker from done")}
        todo = [(str(t), int(T)) for t, T in zip(p["tick"], p["T"], strict=True) if str(t) not in have]
        for i in range(0, len(todo), 100):
            b = get(f"{KALSHI}/historical/markets?limit=100&tickers=" + ",".join(t for t, _ in todo[i : i + 100]), pace)
            c.executemany("insert or replace into r values(?,?)", [(x["ticker"], x["result"]) for x in json.loads(b or b'{"markets":[]}')["markets"]])
        value = lambda x, s: None if not x.get(s) or x[s].get("close") is None else float(x[s]["close"])  # noqa: E731

        def one(w: tuple[str, int]) -> tuple[str, bytes | None]:
            return w[0], get(f"{KALSHI}/historical/markets/{w[0]}/candlesticks?start_ts={w[1] + 60}&end_ts={w[1] + 120}&period_interval=1", pace)

        with ThreadPoolExecutor(4) as pool:
            for t, b in pool.map(one, todo):
                if b is not None:
                    c.executemany("insert or replace into k values(?,?,?,?)", [(t, x["end_period_ts"], value(x, "yes_bid"), value(x, "yes_ask")) for x in json.loads(b)["candlesticks"]])
                    c.execute("insert or ignore into done values(?)", (t,))
        c.commit()
        print(name, "loaded", round(time.time() - t0), "s", flush=True)
    print("DONE", flush=True)


def prices(p: dict, K: dict, late: int) -> tuple[np.ndarray, np.ndarray]:
    """Buyer's and seller's price at the end of the first (or the second) minute; not a number where there is none or the gap is over 20 cents."""
    q = np.array([[np.nan if v is None else v for v in K.get(str(t), {}).get(int(T) + 60 * (1 + late), (None, None))[:2]] for t, T in zip(p["tick"], p["T"], strict=True)])
    bad = ~((q[:, 0] > 0) & (q[:, 1] < 1) & (q[:, 1] > q[:, 0]) & (q[:, 1] - q[:, 0] <= 0.2 + 1e-9))
    q[bad] = np.nan
    return q[:, 0], q[:, 1]


def main() -> None:
    m, limit = rule()
    with sqlite3.connect(EARLY / "raw/k.db") as q:
        w = q.execute("select ticker,open_ts,close_ts,result from m where close_ts-open_ts=900 and close_ts<? and result in ('yes','no') order by open_ts", (FROM_HERE,)).fetchall()
    T = np.array([x[1] for x in w])
    f = number(m, m["D"], m["M"], T)
    ok = np.abs(f) >= limit
    sets = {"Bitcoin, Dec 10 to Mar 18": (dict(tick=np.array([x[0] for x in w])[ok], T=T[ok], close=T[ok] + 900, side=np.where(f[ok] >= 0, 1, -1)), minutes(EARLY / "raw/k.db"), {x[0]: x[3] for x in w})}
    with sqlite3.connect(STORE / "coins.db") as q:
        R, K = dict(q.execute("select ticker,result from r where result in ('yes','no')")), {}
        for t, s, b, a in q.execute("select ticker,end_ts,bc,ac from k"):
            K.setdefault(t, {})[s] = (b, a)
    sets |= {f"{n}, Mar 19 to Aug 31": (picks(m, limit, n), K, R) for n in COINS}
    out, every = {}, {0: [], 1: []}
    for name, (p, K, R) in sets.items():
        known = np.array([R.get(str(t)) is not None for t in p["tick"]])
        y = np.array([R.get(str(t)) == "yes" for t in p["tick"]])
        out[name] = dict(picked=len(p["tick"]), without_result=int((~known).sum()))
        for late in (0, 1):
            bid, ask = prices(p, K, late)
            pay = np.round(np.where(p["side"] == 1, ask, 1 - bid), 4)
            b = dict(ok=known & np.isfinite(pay) & (pay >= 0.01) & (pay <= CAP), pay=np.nan_to_num(pay), win=np.where(p["side"] == 1, y, ~y), close=p["close"])
            every[late].append(b)
            out[name]["a minute later" if late else "judge"] = score(held(b), b) | dict(average_price=100 * float(pay[b["ok"]].mean()))
    for late, parts in every.items():
        b = {k: np.concatenate([x[k] for x in parts]) for k in parts[0]}
        out["ALL TOGETHER" + (", a minute later" if late else "")] = score(held(b), b)
    a, late = out["ALL TOGETHER"], out["ALL TOGETHER, a minute later"]
    out["verdict"] = "a lead, counted on new windows" if a["range"][0] > 0 and late["cents"] > 0 else "ends"
    coins = [x for x in every[0][1:]]
    b = {k: np.concatenate([x[k] for x in coins]) for k in coins[0]}
    out["the three coins together"] = score(held(b), b)
    (RESULTS / "r14_last.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    fetch() if sys.argv[1:] == ["fetch"] else main()
