"""Round two, R15: writes down, once a minute, the order books of Kalshi's crypto markets that pay for waiting orders. Public data only.

    python -m research.lab.r15_books HOURS   # adds to LAB_DATA/r2/r15/books.db
"""

from __future__ import annotations

import json
import sqlite3
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from .paths import DATA
from .r2_r5 import KALSHI, Pace, get

STORE = DATA / "r2/r15"
CRYPTO = ("KXBTC", "KXETH", "KXSOL", "KXXRP", "KXDOGE", "KXBNB", "KXHYPE", "KXARCRYPTO", "KXZEC")


def programs(pace: Pace, status: str = "active") -> list[dict]:
    """Every reward period Kalshi lists, all pages."""
    L, c = [], ""
    while True:
        b = get(f"{KALSHI}/incentive_programs?status={status}&limit=1000" + (f"&cursor={urllib.parse.quote(c)}" if c else ""), pace)
        d = json.loads(b or b"{}")
        L += d.get("incentive_programs") or []
        c = d.get("next_cursor")
        if not c:
            return L


def levels(o: dict, side: str) -> list[tuple[float, float]]:
    """Waiting bids of one side, best first: price in cents, contracts."""
    return sorted(((round(100 * float(p), 2), float(n)) for p, n in o.get(f"{side}_dollars") or []), reverse=True)


def main(hours: float) -> None:
    STORE.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(STORE / "books.db")
    c.executescript("create table if not exists book(ts int,ticker text,side text,levels text,primary key(ts,ticker,side)); create table if not exists program(id text primary key,ticker text,body text);")
    pace, end, seen, P = Pace(4), time.time() + 3600 * hours, 0.0, []
    while time.time() < end:
        if time.time() - seen > 3600:
            P = [x for x in programs(pace) if x["incentive_type"] == "liquidity" and x["market_ticker"].startswith(CRYPTO)]
            c.executemany("insert or ignore into program values(?,?,?)", [(x["id"], x["market_ticker"], json.dumps(x)) for x in P])
            seen = time.time()
        ts = int(time.time() // 60 * 60)
        with ThreadPoolExecutor(4) as pool:
            T = sorted({x["market_ticker"] for x in P})
            for t, b in zip(T, pool.map(lambda t: get(f"{KALSHI}/markets/{t}/orderbook", pace, 4), T), strict=True):
                if b:
                    o = json.loads(b).get("orderbook_fp") or {}
                    c.executemany("insert or ignore into book values(?,?,?,?)", [(ts, t, s, json.dumps(levels(o, s)[:60])) for s in ("yes", "no")])
        c.commit()
        time.sleep(max(1.0, ts + 60 - time.time()))


if __name__ == "__main__":
    main(float(sys.argv[1]))
