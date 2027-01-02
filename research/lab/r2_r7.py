"""Round two, idea R7: Polymarket's trades on the same 15 minutes. Public data, read only.

    python -m research.lab.r2_r7 fetch    # trades of every older window, can be stopped and started again
    python -m research.lab.r2_r7 look     # what the inputs look like, without results
    python -m research.lab.r2_r7 test     # the versions below, scored by round2.evaluate

Polymarket runs its own "Bitcoin up or down" market on the same 15 minutes. Its old one-minute prices are gone, its trades are kept.
A trade is stamped when it is written to the chain, a few seconds after the deal, so a trade stamped at or before the decision was known by then.
Its line and its settlement come from Chainlink and not from Kalshi's index, so the two prices may differ a little for good reasons.

Versions, fixed before any score was seen:
    r7a  the crowd's price: middle of the last buy and the last sell of "Up", its distance to Kalshi's price, and how old it is
    r7b  r7a and who was in a hurry: money for Up minus money for Down in the last 30, 60 and 300 seconds, as a share of all money
    r7c  r7b and what moved: Polymarket's price now against 60 seconds ago, and the same move minus Kalshi's own minute
"""

from __future__ import annotations

import json
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import data
from .paths import DATA, PRIMARY

DIR = DATA / "r2/r7"
DB = DIR / "trades.db"
GAMMA = "https://gamma-api.polymarket.com/markets?closed=true&limit=100"
TRADES = "https://data-api.polymarket.com/v2/trades?limit=1000&condition="


class Pace:
    """One queue for all threads: at most `rate` requests a second, slower after every "too many requests"."""

    def __init__(self, rate: float) -> None:
        self.gap, self.next, self.lock, self.told_off = 1 / rate, 0.0, threading.Lock(), 0

    def wait(self) -> None:
        with self.lock:
            at = max(time.monotonic(), self.next)
            self.next = at + self.gap
        time.sleep(max(0.0, at - time.monotonic()))

    def slower(self, seconds: float) -> None:
        with self.lock:
            self.told_off += 1
            self.next = max(self.next, time.monotonic() + seconds)


def get(url: str, pace: Pace) -> object:
    for k in range(8):
        pace.wait()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "candles"}), timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504):
                raise
            pace.slower(float(e.headers.get("Retry-After") or 2 + k))
        except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError):
            time.sleep(1 + k)
    raise RuntimeError("gave up")


def markets(opens: list[int], pace: Pace) -> dict[int, str]:
    """Opening second of a window -> Polymarket's id of the same 15 minutes."""
    parts = [opens[i : i + 40] for i in range(0, len(opens), 40)]
    with ThreadPoolExecutor(6) as X:
        found = X.map(lambda p: get(GAMMA + "".join(f"&slug=btc-updown-15m-{o}" for o in p), pace), parts)
        return {int(m["slug"].rsplit("-", 1)[1]): m["conditionId"] for page in found for m in page}


def trades(condition: str, pace: Pace) -> np.ndarray:
    """Second, price of Up, money (plus: in a hurry for Up, minus: for Down). No wallet is kept."""
    out, cursor = [], None
    while True:
        d = get(TRADES + condition + (f"&cursor={cursor}" if cursor else ""), pace)
        for x in d["data"]:
            up, buy = x["outcome"] == "Up", x["side"] == "BUY"
            out.append((x["timestamp"], x["price"] if up else 1 - x["price"], (1 if up == buy else -1) * x["size"] * x["price"]))
        cursor = d["pagination"].get("next_cursor")
        if not cursor:
            return np.array(out[::-1], float).reshape(-1, 3)


def fetch(threads: int = 16, rate: float = 25.0, minutes: float = 1e9) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    opens = [int(c) - 900 for c in data.load(PRIMARY)["close"]]
    pace, t0 = Pace(rate), time.monotonic()
    with sqlite3.connect(DB, check_same_thread=False) as q:
        q.execute("create table if not exists m (open integer primary key, condition text)")
        q.execute("create table if not exists w (open integer primary key, n integer, a blob)")
        known = {o for (o,) in q.execute("select open from m")}
        if len(known) < len(opens):
            q.executemany("insert or replace into m values (?,?)", markets([o for o in opens if o not in known], pace).items())
            q.commit()
        done = {o for (o,) in q.execute("select open from w")}
        todo = [r for r in q.execute("select open, condition from m") if r[0] not in done]
        np.random.default_rng(7).shuffle(todo)  # any part that is loaded is a fair part of the whole
        print(f"{len(opens)} windows, {len(opens) - len(done) - len(todo)} not on Polymarket, {len(todo)} to load", flush=True)
        lock, n, bad = threading.Lock(), [0], [0]

        def one(r: tuple[int, str]) -> None:
            if time.monotonic() - t0 > 60 * minutes:
                return
            try:
                a = trades(r[1], pace)
            except Exception as e:  # noqa: BLE001  a failed window is loaded by the next run
                bad[0] += 1
                print("failed", r[0], repr(e)[:120], flush=True)
                return
            with lock:
                q.execute("insert or replace into w values (?,?,?)", (int(r[0]), len(a), a.astype(np.float64).tobytes()))
                n[0] += 1
                if n[0] % 200 == 0:
                    q.commit()
                    print(n[0], "of", len(todo), "in", round(time.monotonic() - t0), "s, told to slow down", pace.told_off, "times", flush=True)

        with ThreadPoolExecutor(threads) as X:
            list(X.map(one, todo))
        q.commit()
        print("done", n[0], "failed", bad[0], round(time.monotonic() - t0), "s", flush=True)


NAMES = ["pm_logit", "pm_minus_kalshi", "pm_age", "pm_rush30", "pm_rush60", "pm_rush300", "pm_money", "pm_move60", "pm_move60_minus_kalshi"]
VERSIONS = {"r7a": NAMES[:3], "r7b": NAMES[:7], "r7c": NAMES}


def middle(a: np.ndarray, t: float) -> tuple[float, float]:
    """Middle of the last buy and the last sell of Up at or before `t`, and the age of the newest trade."""
    k = int(np.searchsorted(a[:, 0], t, "right"))
    if not k:
        return np.nan, np.nan
    b = a[max(0, k - 400) : k]
    last = [b[s][-1] for s in (b[:, 2] > 0, b[:, 2] < 0) if s.any()]
    last = [x[1] for x in last if x[0] >= b[-1, 0] - 60]
    return float(np.mean(last)), t - b[-1, 0]


def row(a: np.ndarray, T: float, k_logit: float, k_move: float) -> list[float]:
    lo = lambda p: float(np.log(np.clip(p, 0.01, 0.99) / (1 - np.clip(p, 0.01, 0.99))))  # noqa: E731
    p, age = middle(a, T)
    p0, _ = middle(a, T - 60)
    if not np.isfinite(p) or not np.isfinite(p0):
        return [np.nan] * len(NAMES)
    m = a[(a[:, 0] > T - 300) & (a[:, 0] <= T)]
    rush = [m[m[:, 0] > T - s, 2].sum() / max(np.abs(m[m[:, 0] > T - s, 2]).sum(), 50.0) for s in (30, 60, 300)]
    return [lo(p), lo(p) - k_logit, np.log1p(age), *rush, np.log1p(np.abs(m[:, 2]).sum()), lo(p) - lo(p0), lo(p) - lo(p0) - k_move]


def inputs() -> tuple[dict, np.ndarray]:
    d = data.load(PRIMARY)
    at = {int(c) - 900: i for i, c in enumerate(d["close"])}
    k, k1 = (d["X"][:, d["names"].index(n)] for n in ("k_logit", "k_dlogit1"))
    F = np.full((len(d["tick"]), len(NAMES)), np.nan)
    with sqlite3.connect(f"file:{DB}?mode=ro", uri=True) as q:
        for o, a in q.execute("select open, a from w"):
            i = at.get(o)
            if i is not None:
                F[i] = row(np.frombuffer(a).reshape(-1, 3), float(d["T"][i]), k[i], k1[i])
    return d, F


def look() -> None:
    """What the inputs look like, and that nothing after the decision second moves them. No results are read here."""
    d, F = inputs()
    ok = np.isfinite(F).all(1)
    print("windows", ok.sum(), "of", len(ok), "by month", {str(m): int(n) for m, n in zip(*np.unique(d["T"][ok].astype("M8[s]").astype("M8[M]"), return_counts=True), strict=True)})
    for j, n in enumerate(NAMES):
        print(f"{n:24s}", np.round(np.percentile(F[ok, j], [1, 25, 50, 75, 99]), 3))
    print("same as Kalshi's price:", np.round(np.corrcoef(F[ok, 0], d["X"][ok, d["names"].index("k_logit")])[0, 1], 4))
    g = np.random.default_rng(1)
    with sqlite3.connect(f"file:{DB}?mode=ro", uri=True) as q:
        for o, b in q.execute("select open, a from w limit 500"):
            a = np.frombuffer(b).reshape(-1, 3).copy()
            r = row(a, o + 300.0, 0.0, 0.0)
            late = a[:, 0] > o + 300
            a[late, 1:] = g.random((late.sum(), 2))
            assert np.array_equal(r, row(a, o + 300.0, 0.0, 0.0), equal_nan=True) and np.array_equal(r, row(a[~late], o + 300.0, 0.0, 0.0), equal_nan=True)
    print("500 windows: trades after the decision change nothing")


def test() -> None:
    from .round2 import evaluate

    d, F = inputs()
    for v, cols in VERSIONS.items():
        r = evaluate(v, d["tick"], F[:, [NAMES.index(c) for c in cols]], cols, threads=2, note="Polymarket trades")
        print(v, r["windows_scored"], {k: round(x, 2) for k, x in r["right"].items()}, json.dumps(r["full_against_blend1"]), json.dumps(r["full_against_kalshi"]), r["verdict"], flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "fetch":
        fetch(minutes=float(sys.argv[2]) if len(sys.argv) > 2 else 1e9)
    else:
        {"look": look, "test": test}[sys.argv[1]]()
