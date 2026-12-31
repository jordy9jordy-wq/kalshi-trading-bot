"""Round two, idea R2: what Kalshi's other markets say at the decision second (10 minutes before the close).

The public trade list of all of Kalshi is read backwards from T, one page of 1,000 trades a window. It holds the last prices of the
15-minute markets of other coins and of the hourly Bitcoin ladder (KXBTCD), all from the last seconds before T.
The trade list is used in place of the quote candles because the archive gives candles for one market a request only.
  python -m research.lab.r2_r2 fetch      load the pages (random order, can be stopped and started again)
  python -m research.lab.r2_r2 inputs     build the inputs and print how full they are (no results are read)
  python -m research.lab.r2_r2 check      damage everything after T and see that no input changes
  python -m research.lab.r2_r2 test       the three versions through round2.evaluate
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import random
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

import numpy as np
from scipy.stats import norm

from .paths import DATA, PRIMARY, SHARED, SPLIT

OUT = DATA / "r2/r2"
API = "https://api.elections.kalshi.com/trade-api/v2"
COINS = ("ETH", "SOL", "XRP", "DOGE", "BNB")
KEEP = tuple(f"KX{c}15M-" for c in (*COINS, "HYPE")) + ("KXBTCD-", "KXBTC-")
RATE, THREADS = 5.7, 4
S0 = 1773532800  # first second of the one-second Bitcoin prices (out/s_c.npy)
LEFT = 600 - 60 + 20.33  # variance time left of a 60-second average that ends 600 seconds from now
AVERAGE_OF = ("ETH", "SOL", "XRP", "DOGE", "BNB")
A = ["lean_ETH", "lean_SOL", "lean_XRP", "lean_avg", "lean_avg_less_btc"]
B = ["lad_gap", "lad_width", "lad_lean", "lad_lean_same_close"]
VERSIONS = {"R2a": A, "R2b": B, "R2c": A + B}


def windows() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Ticker, decision second and line of every older window. Results are not read."""
    z = np.load(DATA / f"out/feat_{PRIMARY}.npz")
    k = z["close"] <= SPLIT
    return z["tick"][k], z["T"][k].astype(int), z["strike"][k]


class Api:
    """GET with a shared speed limit and a wait after 429."""

    def __init__(self) -> None:
        self.lock, self.next, self.again = threading.Lock(), time.time(), 0

    def get(self, path: str) -> dict:
        for k in range(12):
            with self.lock:
                t = max(time.time(), self.next)
                self.next = t + 1 / RATE
            time.sleep(max(0.0, t - time.time()))
            try:
                q = urllib.request.Request(API + path, headers={"User-Agent": "candles", "Accept-Encoding": "gzip"})
                with urllib.request.urlopen(q, timeout=30) as f:
                    b = f.read()
                    return json.loads(gzip.decompress(b) if f.headers.get("Content-Encoding") == "gzip" else b)
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
                self.again += 1
                time.sleep(min(20, 1 + k + random.random()))
        raise RuntimeError("no answer: " + path)


def seconds(s: str) -> float:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def fetch() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(OUT / "tape.db")
    c.executescript(
        "pragma journal_mode=wal; create table if not exists page(tick text primary key, T int, first real, last real, n int);"
        "create table if not exists t(tick text, ticker text, at real, yes real, buy int, q real);"
    )
    have = {t for (t,) in c.execute("select tick from page")}
    tick, T, _ = windows()
    todo = [(str(tick[i]), int(T[i])) for i in np.random.default_rng(20261231).permutation(len(tick)) if str(tick[i]) not in have]
    api, t0 = Api(), time.time()

    def one(w: tuple[str, int]) -> tuple[str, int, list]:
        return *w, api.get(f"/historical/trades?limit=1000&min_ts={w[1] - 600}&max_ts={w[1]}")["trades"]

    with ThreadPoolExecutor(THREADS) as pool:
        for i in range(0, len(todo), 200):
            for tk, at, L in pool.map(one, todo[i : i + 200]):
                own, rows, s = 0, [], [seconds(x["created_time"]) for x in L]
                for x, a in zip(L, s, strict=True):
                    mine = x["ticker"] == tk
                    own += mine
                    if a < at and not x["is_block_trade"] and (x["ticker"].startswith(KEEP) or (mine and own <= 5)):
                        rows.append((tk, x["ticker"], a, float(x["yes_price_dollars"]), int(x["taker_side"] == "yes"), float(x["count_fp"])))
                c.executemany("insert into t values(?,?,?,?,?,?)", rows)
                c.execute("insert into page values(?,?,?,?,?)", (tk, at, min(s, default=None), max(s, default=None), len(L)))
            c.commit()
            print(i + 200, len(todo), round(time.time() - t0), "again", api.again, flush=True)
    c.execute("create index if not exists by_window on t(tick)")
    c.commit()
    print("DONE", c.execute("select count(*) from page").fetchone(), flush=True)


def lo(p: float | np.ndarray) -> np.ndarray:
    p = np.clip(p, 0.005, 0.995)
    return np.log(p / (1 - p))


class Prices:
    """Bitcoin second by second, the coins minute by minute, and the older windows' own inputs."""

    def __init__(self) -> None:
        self.sec = np.array(np.load(DATA / "out/s_c.npy", mmap_mode="r")[: SPLIT + 86400 - S0], float)
        z = np.load(SHARED / "binance_1min_10coins.npz")
        self.m0 = int(z["t"][0])
        self.bars = {c: np.stack([z[f"{c}_{k}"] for k in "ohlc"], 1).astype(float) for c in AVERAGE_OF}
        f = np.load(DATA / f"out/feat_{PRIMARY}.npz")
        k, n = f["close"] <= SPLIT, [str(x) for x in f["names"]]
        self.tick, self.T, self.strike = f["tick"][k], f["T"][k].astype(int), f["strike"][k]
        self.own = {x: f["X"][k][:, n.index(x)].astype(float) for x in ("k_logit", "fv", "lvol", "dist_bp")}


def last_price(t: list[tuple], T: int) -> float | None:
    """Middle of the last price a buyer paid and the last price a seller got; only the newest price when the other is 15 s older."""
    t = [x for x in t if T - 60 <= x[1] < T]
    if not t:
        return None
    new = max(t, key=lambda x: x[1])
    side = [max((x for x in t if x[3] == b), key=lambda x: x[1], default=None) for b in (0, 1)]
    p = [x[2] for x in side if x and new[1] - x[1] <= 15]
    return float(np.mean(p))


def coin_fair(bar: np.ndarray, j: int) -> float:
    """Log odds of YES from the coin's own move since the line was set (bar j is the last complete minute) and its last hour's movement."""
    ref, r = bar[j - 5].mean(), np.diff(np.log(bar[j - 60 : j + 1, 3]))
    sd = np.sqrt((np.mean(r[-15:] ** 2) + np.mean(r**2)) / 2 / 60) + 1e-7
    return float(lo(norm.cdf(np.log(bar[j, 3] / ref) / (sd * np.sqrt(LEFT)))))


def index_gap(P: Prices, i: int) -> float:
    """Kalshi's index against Binance, seen when the line was set. A window without a usable line takes the one before it."""
    for k in range(i, max(i - 200, -1), -1):
        s = int(P.T[k]) - S0
        g = np.log(P.strike[k] / P.sec[s - 360 : s - 300].mean()) if P.strike[k] > 0 else np.nan
        if abs(g) < 0.004:
            return float(g)
    return 0.0


def ladder(P: Prices, i: int, tape: list[tuple]) -> dict[str, float]:
    """A line through the ladder's prices (as normal scores) against the distance of each strike: gives the crowd's middle and width.
    A second line, mostly through the strikes near our own line, gives the ladder's chance for the 15-minute market."""
    T, end = int(P.T[i]), -(-(int(P.T[i]) + 600) // 3600) * 3600
    ev = dt.datetime.fromtimestamp(end, ZoneInfo("America/New_York")).strftime("KXBTCD-%y%b%d%H-T").upper()
    new: dict[tuple, tuple] = {}
    for x in tape:  # last trade per strike and side
        if x[0].startswith(ev) and T - 60 <= x[1] < T and 0.04 <= x[2] <= 0.96 and x[1] >= new.get((x[0], x[3]), (0, 0))[1]:
            new[x[0], x[3]] = x
    if not new:
        return dict.fromkeys(B, 0.0)
    L, basis = list(new.values()), index_gap(P, i)
    vol, left = np.exp(P.own["lvol"][i]) / 1e4, end - T - 60 + 20.33
    w0 = vol * np.sqrt(left)
    x = np.array([np.log(float(k[0][len(ev) :]) / P.sec[int(k[1]) - S0 - 1]) - basis for k in L]) / w0
    q = norm.ppf([k[2] for k in L])
    h = 1 / ((0.02 / norm.pdf(q)) ** 2 + 0.05**2)
    M = np.stack([np.ones(len(L)), -x], 1)


    def fit(h: np.ndarray, prior: np.ndarray, strength: np.ndarray) -> np.ndarray:
        r = np.linalg.solve((M * h[:, None]).T @ M + np.diag(strength), (M * h[:, None]).T @ q + strength * prior)
        return np.array([r[0], np.clip(r[1], 0.3, 3)])

    a, b = whole = fit(h, np.array([0.0, 1.0]), np.array([1.0, 4.0]))
    gap = a / b  # in units of w0, as x
    at = gap - (P.own["dist_bp"][i] / 1e4 / w0 + gap) * np.sqrt(left / LEFT)  # the strike as many widths away as our line is
    a2, b2 = fit(h * np.exp(-(((x - at) / 0.4) ** 2) / 2), whole, np.array([4.0, 4.0]))
    lean = float(np.clip(lo(norm.cdf(a2 - b2 * at)) - P.own["k_logit"][i], -2, 2))
    return dict(
        lad_gap=float(np.clip(gap * np.sqrt(left / LEFT), -3, 3)),
        lad_width=-float(np.log(b)),
        lad_lean=lean,
        lad_lean_same_close=lean * (end == T + 600),
    )


def coins(P: Prices, i: int, tape: list[tuple]) -> dict[str, float]:
    """The part of each coin's log odds that its own price does not explain. A coin without a trade in the last minute counts as 0."""
    T, ev = int(P.T[i]), str(P.tick[i]).split("-", 1)[1]
    j, lean = (T - 60 - P.m0) // 60, {}
    for c in AVERAGE_OF:
        p = last_price([x for x in tape if x[0] == f"KX{c}15M-{ev}"], T)
        if p is not None:
            lean[c] = float(np.clip(lo(np.clip(p, 0.02, 0.98)) - coin_fair(P.bars[c], j), -2, 2))
    avg = float(np.mean(list(lean.values()))) if lean else 0.0
    own = float(np.clip(P.own["k_logit"][i] - P.own["fv"][i], -2, 2))
    return {f"lean_{c}": lean.get(c, 0.0) for c in ("ETH", "SOL", "XRP")} | dict(lean_avg=avg, lean_avg_less_btc=avg - own if lean else 0.0)


def tapes() -> dict[str, list[tuple]]:
    with sqlite3.connect(f"file:{OUT}/tape.db?mode=ro", uri=True) as c:
        o: dict[str, list[tuple]] = {t: [] for (t,) in c.execute("select tick from page")}
        for tk, *x in c.execute("select tick, ticker, at, yes, buy from t"):
            o[tk].append(tuple(x))
    return o


def build(P: Prices, tape: dict[str, list[tuple]], rows: np.ndarray) -> np.ndarray:
    r = [coins(P, i, tape[str(P.tick[i])]) | ladder(P, i, tape[str(P.tick[i])]) for i in rows]
    return np.array([[x[n] for n in A + B] for x in r])


def inputs() -> None:
    P, tape = Prices(), tapes()
    rows = np.array([i for i, t in enumerate(P.tick) if str(t) in tape])
    F = build(P, tape, rows)
    np.savez_compressed(OUT / "inputs.npz", tick=P.tick[rows], F=F, names=np.array(A + B))
    print("windows with inputs", len(rows), "of", len(P.tick))
    k, f = P.own["k_logit"][rows], P.own["fv"][rows]
    for n, x in zip(A + B, F.T, strict=True):
        print(f"{n:22s} filled {np.mean(x != 0):.3f} mean {x.mean():+.3f} sd {x.std():.3f} 1/50/99% {np.round(np.percentile(x, (1, 50, 99)), 2)} "
              f"with Kalshi's price {np.corrcoef(x, k)[0, 1]:+.2f} with the BTC lean {np.corrcoef(x, k - f)[0, 1]:+.2f}")


def check(n: int = 400) -> None:
    """Every number that belongs to a moment at or after T is replaced by nonsense, window by window. No input may change."""
    P, tape = Prices(), tapes()
    rows = [i for i, t in enumerate(P.tick) if str(t) in tape]
    rows, g = random.Random(5).sample(rows, min(n, len(rows))), np.random.default_rng(5)
    late = sum(x[1] >= P.T[i] for i in rows for x in tape[str(P.tick[i])])
    same = moved = 0
    for i in rows:
        T, tk = int(P.T[i]), str(P.tick[i])
        before = build(P, tape, np.array([i]))
        s, j = T - S0, (T - P.m0) // 60  # bar j starts at T
        keep = P.sec[s : s + 4000].copy(), {c: b[j : j + 70].copy() for c, b in P.bars.items()}, tape[tk]
        P.sec[s : s + 4000] *= g.uniform(0.5, 2, len(keep[0]))
        for b in P.bars.values():
            b[j : j + 70] *= g.uniform(0.5, 2, (70, 4))
        tape[tk] = keep[2] + [(x[0], T + g.uniform(0, 600), g.uniform(0.05, 0.95), int(g.integers(2))) for x in keep[2]]
        same += np.array_equal(before, build(P, tape, np.array([i])))
        P.sec[s - 1] *= 1.01  # the test of the check: the last second and minute before T must matter
        for b in P.bars.values():
            b[j - 1, 3] *= 1.01
        moved += not np.array_equal(before, build(P, tape, np.array([i])))
        P.sec[s - 1] /= 1.01
        P.sec[s : s + 4000] = keep[0]
        for c, b in P.bars.items():
            b[j - 1, 3] /= 1.01
            b[j : j + 70] = keep[1][c]
        tape[tk] = keep[2]
    print(f"windows {len(rows)}: trades at or after T in the file {late}; unchanged after damage {same}; changed when the last moment before T moves {moved}")


def test() -> None:
    from . import round2

    z = np.load(OUT / "inputs.npz")
    n = [str(x) for x in z["names"]]
    for idea, cols in VERSIONS.items():
        r = round2.evaluate(idea, z["tick"], z["F"][:, [n.index(c) for c in cols]], cols, threads=1, note="last trades before T; no trade counts as 0")
        print(json.dumps(r, indent=1), flush=True)


if __name__ == "__main__":
    {"fetch": fetch, "inputs": inputs, "check": check, "test": test}[sys.argv[1]]()
