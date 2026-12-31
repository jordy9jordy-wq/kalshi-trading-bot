"""Round two, idea R3: every single trade on the Binance futures market (BTCUSDT perpetual), Mar 15 to Aug 31 2026.

Each day's trade file is boiled down to one row per second; the inputs for a window use only the seconds before its decision second T.
Binance stamps a line with its first fill, and the line's size can hold fills of the next 100 ms (seen in the raw fills of Jun 10: 43% of the
volume sits in such lines). So a price counts from its stamp, and a size only 100 ms later, when the line is surely complete.
python -m research.lab.r2_r3 fetch     download, compare with the published checksum, reduce, delete the download (can be stopped and restarted)
python -m research.lab.r2_r3 check     looks at the inputs only, never at a result: other sources agree, nothing after T is used
python -m research.lab.r2_r3 test a    the one test of round two for version a, b or c. The versions were fixed before the first was scored.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import sys
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.csv as pc

from . import data, round2
from .paths import DATA, PRIMARY, SHARED, SPLIT

URL = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision/data/futures/um/daily/aggTrades/BTCUSDT/"
OUT = DATA / "r2/r3"
FIRST, LAST, DAY = dt.date(2026, 3, 15), dt.date(2026, 8, 31), 86400
S0 = 1773532800  # Mar 15 2026 00:00 UTC, also the first second of the spot arrays
SECONDS = SPLIT - S0  # nothing from Sep 1 2026 on is ever read
PER_SECOND = ("last", "signed", "volume", "trades", "big")
OPEN_MS = 100  # a line can still grow this long after its stamp

LEAD = ["lead1", "lead2", "lead5", "lead10", "lead30"]
VERSIONS = {
    "a": ["gap60", "gap900", "lead5", "flow60", "flow300", "big300"],
    "b": ["gap60", "gap300", "gap900", *LEAD, "flow5", "flow15", "flow60", "flow300", "big60", "big300", "against60", "against300"],
    "c": LEAD[:4],
}


def days() -> list[dt.date]:
    return [FIRST + dt.timedelta(k) for k in range((LAST - FIRST).days + 1)]


def get(url: str) -> bytes:
    for k in range(6):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "candles"}), timeout=120).read()
        except OSError as e:
            err = e
            time.sleep(2**k)
    raise RuntimeError(f"{url}: {err}")


def download(day: dt.date) -> Path:
    f = OUT / f"zip/BTCUSDT-aggTrades-{day}.zip"
    if not f.exists():
        b, want = get(URL + f.name), get(URL + f.name + ".CHECKSUM").split()[0].decode()
        if hashlib.sha256(b).hexdigest() != want:
            raise RuntimeError(f"{f.name}: checksum differs")
        f.with_suffix(".part").write_bytes(b)
        f.with_suffix(".part").rename(f)
    return f


def read(f: Path) -> tuple[np.ndarray, ...]:
    """Time in ms, price, size and trade count of each line, and whether the buyer was the one in a hurry."""
    cols = {"price": pa.float64(), "quantity": pa.float64(), "first_trade_id": pa.int64(), "last_trade_id": pa.int64()}
    cols |= {"transact_time": pa.int64(), "is_buyer_maker": pa.bool_()}
    with zipfile.ZipFile(f) as z, z.open(z.namelist()[0]) as s:
        t = pc.read_csv(
            s, pc.ReadOptions(use_threads=False), convert_options=pc.ConvertOptions(include_columns=list(cols), column_types=cols)
        )
    p, q, a, b, ms, maker = (t[c].to_numpy() for c in cols)
    return ms, p, q, b - a + 1, ~maker


def reduce(ms: np.ndarray, p: np.ndarray, q: np.ndarray, n: np.ndarray, buy: np.ndarray, start: int, big_from: float) -> dict:
    """One row per second. `last` is empty (nan) in a second without a trade. An order is what one side took within one millisecond.
    Sizes have one row more: what was still open at midnight belongs to the next day."""
    if (np.diff(ms) < 0).any():
        o = np.argsort(ms, kind="stable")
        ms, p, q, n, buy = ms[o], p[o], q[o], n[o], buy[o]
    s = ms // 1000 - start
    if s[0] < 0 or s[-1] >= DAY:
        raise ValueError("a trade outside its day")
    full = (ms + OPEN_MS) // 1000 - start
    add = lambda k, w: np.bincount(k, w, DAY + 1)  # noqa: E731
    last = np.full(DAY, np.nan)
    last[s] = p  # lines are in time order, so the last one of a second stays
    sq = np.where(buy, q, -q)
    new = np.flatnonzero(np.r_[True, (np.diff(ms) != 0) | (buy[1:] != buy[:-1])])
    order = np.add.reduceat(sq, new)
    b = np.abs(order) >= big_from
    r = dict(last=last, signed=add(full, sq), volume=add(full, q), trades=add(full, n), big=add(full[new][b], order[b]))
    return r | dict(q99=np.quantile(np.abs(order), 0.99), big_from=big_from, orders=len(order), big_orders=int(b.sum()), lines=len(ms))


def big_from(day: dt.date) -> float:
    """The largest 1% of orders, by the size known from the three days before (their mean). The first three days have none."""
    f = [OUT / f"day/{day - dt.timedelta(k)}.npz" for k in (1, 2, 3)]
    return float(np.mean([np.load(x)["q99"] for x in f])) if day >= FIRST + dt.timedelta(3) else np.inf


def fetch() -> None:
    for k in ("zip", "day"):
        (OUT / k).mkdir(parents=True, exist_ok=True)
    todo = [d for d in days() if not (OUT / f"day/{d}.npz").exists()]
    with ThreadPoolExecutor(3) as pool:
        ahead = {d: pool.submit(download, d) for d in todo[:4]}
        for k, d in enumerate(todo):
            f = ahead.pop(d).result()
            if k + 4 < len(todo):
                ahead[todo[k + 4]] = pool.submit(download, todo[k + 4])
            r = reduce(*read(f), S0 + (d - FIRST).days * DAY, big_from(d))
            tmp = OUT / f"day/{d}.part.npz"
            np.savez_compressed(tmp, **r)
            tmp.rename(OUT / f"day/{d}.npz")
            f.unlink()
            print(d, r["lines"], "lines", r["orders"], "orders, big from", round(r["big_from"], 3), "that was", r["big_orders"], flush=True)


def carry(x: np.ndarray) -> np.ndarray:
    """Fill a second without a trade with the price before it."""
    k = np.where(np.isnan(x), 0, np.arange(len(x)))
    return x[np.maximum.accumulate(k)]


def seconds() -> dict[str, np.ndarray]:
    """All seconds from S0 up to Aug 31: futures from the day files, spot from the arrays of round one (cut before Sep 1)."""
    z = [np.load(OUT / f"day/{d}.npz") for d in days()]
    a = {k: np.zeros(SECONDS + 1) for k in PER_SECOND[1:]}
    for k in a:
        for j, x in enumerate(z):
            a[k][j * DAY : (j + 1) * DAY + 1] += x[k]
        a[k] = a[k][:SECONDS]
    a["last"], a["spot"] = carry(np.concatenate([x["last"] for x in z])), np.array(np.load(DATA / "out/s_c.npy", mmap_mode="r")[:SECONDS], float)
    assert len(a["last"]) == len(a["spot"]) == SECONDS
    return a


def inputs(a: dict[str, np.ndarray], T: np.ndarray, s0: int = S0) -> dict[str, np.ndarray]:
    """Second s holds the trades in [s, s+1), so at T the newest one that may be used is T - 1."""
    i = T.astype(int) - s0
    fut, spot = np.log(a["last"]), np.log(a["spot"])
    gap = fut - spot
    total = lambda x: np.r_[0.0, np.cumsum(x)]  # noqa: E731
    r5 = np.zeros_like(spot)
    r5[5:] = spot[5:] - spot[:-5]
    c5, cg = total(r5 * r5 / 5), total(gap - gap[0])
    usual = np.sqrt(sum(w * np.maximum((c5[i] - c5[i - n]) / n, 1e-12) for w, n in ((0.4, 300), (0.4, 900), (0.2, 3600))))  # usual spot move in 1 s, as in features.py
    F = dict(_usual=usual)
    for w in (60, 300, 900):  # futures minus spot now, against its own average
        F[f"gap{w}"] = (gap[i - 1] - gap[0] - (cg[i] - cg[i - w]) / w) / (usual * np.sqrt(60))
    for w in (1, 2, 5, 10, 30):  # what futures moved beyond spot
        F[f"lead{w}"] = (gap[i - 1] - gap[i - 1 - w]) / (usual * np.sqrt(w))
    for k, x, ws in (("flow", a["signed"], (5, 15, 60, 300)), ("big", a["big"], (60, 300))):
        c, c2 = total(x), total(x * x)
        size = np.sqrt(np.maximum(c2[i] - c2[i - 3600], 0) / 3600)  # its usual size in 1 s over the last hour
        for w in ws:
            F[f"{k}{w}"] = np.where(size > 1e-9, (c[i] - c[i - w]) / np.maximum(size * np.sqrt(w), 1e-9), 0)
    for w in (60, 300):  # above zero: buyers were in a hurry and the price did not follow
        F[f"against{w}"] = np.tanh(F[f"flow{w}"] / 2) - np.tanh((fut[i - 1] - fut[i - 1 - w]) / (usual * np.sqrt(w)) / 2)
    return {k: v if k == "_usual" else np.clip(v, -8, 8) for k, v in F.items()}


def table() -> tuple[np.ndarray, dict[str, np.ndarray]]:
    d = data.load(PRIMARY)
    assert d["close"].max() <= SPLIT
    return d["tick"], inputs(seconds(), d["T"])


def check() -> None:
    d, a, g = data.load(PRIMARY), seconds(), np.random.default_rng(20261231)
    T, F = d["T"], inputs(a, d["T"])
    print("windows", len(T), "usual move against round one, largest relative difference", np.abs(F["_usual"] * 1e4 / np.exp(d["X"][:, d["names"].index("lvol")]) - 1).max())
    z = np.load(SHARED / "binance_1min_10coins.npz")
    m = np.flatnonzero((z["t"] >= S0) & (z["t"] + 60 <= SPLIT))
    e = z["t"][m] - S0 + 60
    per_min = lambda x: (lambda c: c[e] - c[e - 60])(np.r_[0.0, np.cumsum(x)])  # noqa: E731
    v, tb = z["BTC_v"][m].astype(float), z["BTC_tb"][m].astype(float)
    print("minutes compared with Binance futures candles", len(m), "| close differs by more than 1 in 100,000:", int((np.abs(a["last"][e - 1] / z["BTC_c"][m] - 1) > 1e-5).sum()))
    print("  volume differs by more than 0.1%:", int((np.abs(per_min(a["volume"]) - v) > 1e-3 * v + 0.01).sum()), "| buyers' volume:", int((np.abs((per_min(a["volume"]) + per_min(a["signed"])) / 2 - tb) > 1e-3 * v + 0.01).sum()))
    x, y = np.diff(np.log(a["last"])), np.diff(np.log(a["spot"]))
    print("1 s moves, futures at s with spot at s+k:", {k: round(float(np.corrcoef(x[5:-5], np.roll(y, -k)[5:-5])[0, 1]), 3) for k in range(-3, 4)})
    k = np.flatnonzero(a["trades"] > 0)
    print("seconds without a futures trade:", f"{np.mean(a['trades'] == 0):.4f}", "| longest stretch:", int(np.diff(k).max()) - 1, "s")
    for k, v_ in F.items():
        print(f"  {k:11s} mean {v_.mean():8.4f} sd {v_.std():7.4f} at the clip {np.mean(np.abs(v_) >= 8):.4f} finite {np.isfinite(v_).all()}")
    # Nothing after T: rebuild single windows from the seconds before T plus nonsense after it.
    worst, moved = 0.0, 0
    for w in g.choice(len(T), 400, replace=False):
        i, back = int(T[w]) - S0, 4000
        for spoil in (0, 1):  # 0: spoil from T on, nothing may change. 1: spoil the last second before T too, something must
            b = {k: v_[i - back : min(i + 900, SECONDS)].copy() for k, v_ in a.items()}
            for k in b:
                b[k][back - spoil :] = b[k][back - spoil :] * 1.5 + 7
            n = inputs(b, T[w : w + 1], int(T[w]) - back)
            diff = max(abs(n[k][0] - F[k][w]) for k in F)
            worst, moved = (max(worst, diff), moved) if not spoil else (worst, moved + (diff > 1e-3))
    print("400 windows rebuilt with nonsense from T on: largest change of any input", worst, "| with the second before T spoiled too, changed:", moved)


def check_raw(day: dt.date = dt.date(2026, 6, 10)) -> None:
    """The same from the raw lines of one day: every price stamped at or after T and every size that may hold a fill at or after T is
    changed, then the day is reduced again."""
    a, d = seconds(), data.load(PRIMARY)
    lo = S0 + (day - FIRST).days * DAY
    T = d["T"][(d["T"] >= lo + 5000) & (d["T"] < lo + DAY)]
    f = download(day)
    ms, p, q, n, buy = read(f)
    f.unlink()
    keep = {k: a[k][lo - S0 : lo - S0 + DAY].copy() for k in a}
    F, worst, moved = inputs(keep, T, lo), 0.0, 0
    for w in range(0, len(T), 8):
        for spoil in (0, 1):
            cut = (int(T[w]) - spoil) * 1000
            late = ms + OPEN_MS >= cut
            r = reduce(ms, np.where(ms >= cut, p * 1.3, p), np.where(late, q * 9 + 5, q), n, np.where(late, ~buy, buy), lo, big_from(day))
            b = {k: r[k][:DAY] for k in PER_SECOND} | dict(spot=keep["spot"])
            b["last"] = carry(b["last"])
            diff = max(abs(v[0] - F[k][w]) for k, v in inputs(b, T[w : w + 1], lo).items())
            worst, moved = (max(worst, diff), moved) if not spoil else (worst, moved + (diff > 1e-3))
    print(day, "raw trades from T on changed,", len(range(0, len(T), 8)), "windows: largest change", worst, "| last second changed too, inputs moved in", moved)


def test(version: str) -> None:
    tick, F = table()
    cols = VERSIONS[version]
    r = round2.evaluate("R3" + version, tick, np.column_stack([F[c] for c in cols]), cols, threads=1, note="Binance futures trades, version " + version)
    for k, v in r.items():
        print(k, v)


if __name__ == "__main__":
    {"fetch": fetch, "check": lambda: (check(), check_raw())}[sys.argv[1]]() if sys.argv[1] != "test" else test(sys.argv[2])
