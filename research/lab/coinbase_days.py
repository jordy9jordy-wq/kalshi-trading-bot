"""Coinbase's price for every second of whole days, from its public trades. Strategy two is checked, and later taught, on the price the bot really sees.

    python -m research.lab.coinbase_days        # Mar 18 to Aug 31 2026: every 8th day first, then the days between. About a minute a day.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import numpy as np

from .paths import DATA

URL = "https://api.exchange.coinbase.com/products/BTC-USD/trades?limit=%d&after=%d"
FIRST, DAYS = 1773792000, 167  # Mar 18 2026, 00:00 UTC
BEFORE = 4500
GAP = 1 / 9.5
lock, ready = threading.Lock(), [0.0]


def get(limit: int, after: int) -> list[dict]:
    for k in range(10):
        with lock:
            t = ready[0] = max(time.time(), ready[0] + GAP)
        time.sleep(max(0.0, t - time.time()))
        try:
            with urllib.request.urlopen(urllib.request.Request(URL % (limit, after), headers={"User-Agent": "candles"}), timeout=20) as r:
                return json.load(r)
        except (urllib.error.HTTPError, OSError):
            time.sleep(1 + k)
    raise RuntimeError(f"no answer for trade {after}")


def when(x: dict) -> float:
    return datetime.fromisoformat(x["time"].replace("Z", "+00:00")).timestamp()


def at(trade: int) -> tuple[int, float]:
    return trade, when(get(1, trade + 1)[0])


def newest() -> tuple[int, float]:
    with urllib.request.urlopen(urllib.request.Request(URL.split("&after")[0] % 1, headers={"User-Agent": "candles"}), timeout=20) as r:
        x = json.load(r)[0]
    return x["trade_id"], when(x)


def first_id(t: float, known: list) -> int:
    """The newest trade before t. Trade numbers rise one by one."""
    a = max((q for q in known if q[1] < t), key=lambda q: q[1])
    b = min((q for q in known if q[1] >= t), key=lambda q: q[1])
    while b[0] - a[0] > 1:
        f = (t - a[1]) / max(b[1] - a[1], 1e-9)
        i = min(max(int(a[0] + f * (b[0] - a[0])), a[0] + 1), b[0] - 1) if b[0] - a[0] > 2000 else (a[0] + b[0]) // 2
        q = at(i)
        a, b = (q, b) if q[1] < t else (a, q)
    return a[0]


def day(d: int, known: list) -> None:
    f = DATA / f"raw/cbday/{d}.npz"
    if f.exists():
        return
    lo, hi = first_id(d - BEFORE, known), first_id(d + 86400, known)
    with ThreadPoolExecutor(12) as X:
        R = [x for p in X.map(lambda i: get(1000, i + 1), range(hi, lo, -1000)) for x in p]
    i = np.array([x["trade_id"] for x in R])
    o = np.unique(i, return_index=True)[1]
    t = np.array([when(R[k]) for k in o])
    p = np.array([float(R[k]["price"]) for k in o])
    k = (i[o] > lo) & (i[o] <= hi)
    n = int(k.sum())
    s = np.floor(t[k]).astype(int) - (d - BEFORE)
    last = np.full(BEFORE + 86400, np.nan)
    q = (s >= 0) & (s < len(last))
    last[s[q]] = p[k][q]  # in trade order, so the last one of a second stays
    f.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(f, start=d - BEFORE, last=last, trades=n, expected=hi - lo)
    print(datetime.fromtimestamp(d, UTC).date(), n, "trades of", hi - lo, "seconds with a trade", round(float(np.isfinite(last).mean()), 3), flush=True)


if __name__ == "__main__":
    K = [tuple(x) for x in json.loads((DATA / "idx.json").read_text())]
    for n in sorted(range(DAYS), key=lambda n: next(k for k, step in enumerate((8, 4, 2, 1)) if n % step == 7 % step)):
        day(FIRST + n * 86400, K)
