"""Round two, idea R5: the same 77 inputs, learned from more cases.

R5a adds the windows from Dec 10 2025 to Mar 18 2026, R5b learns from all six moments of a window at once, R5c does both.
Only windows that close up to Aug 31 2026 are read. Own files go to /home/user/lab/r2/r5 (LAB_R5), nothing goes to lab/out or lab/raw.

python -m research.lab.r2_r5 fetch     Kalshi's one-minute quotes and the Binance files (about 30 minutes, can be started again)
python -m research.lab.r2_r5 build     round one's inputs for the early windows, with features.py
python -m research.lab.r2_r5 check     are they the same as round one's where both exist, and does any input look past T?
python -m research.lab.r2_r5 evaluate  R5a, R5b, R5c, once each
"""

from __future__ import annotations

import io
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

LAB = Path("/home/user/lab")
R5 = Path(os.environ.get("LAB_R5", LAB / "r2/r5"))
SHARED = Path("/mnt/project-files/shared-prices")
OLDER_FROM = 1773878400  # round one's first window closes here (Mar 19 2026 00:00 UTC): windows before it are the extra ones
OVERLAP_TO = 1774051200  # two days more, only to compare this build with round one's
S0 = 1765238400  # Dec 9 2025 00:00 UTC, first second of the per-second arrays
KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
BINANCE = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision/data/"
COINS = ("BTC", "ETH", "SOL", "XRP", "DOGE", "BNB")

# ---------------------------------------------------------------- fetch


class Pace:
    """At most `per_second` calls a second over all threads."""

    def __init__(self, per_second: float) -> None:
        self.gap, self.next, self.lock = 1 / per_second, 0.0, threading.Lock()

    def wait(self) -> None:
        with self.lock:
            t = max(time.time(), self.next)
            self.next = t + self.gap
        time.sleep(max(0.0, t - time.time()))

    def hold(self, seconds: float) -> None:
        with self.lock:
            self.next = max(self.next, time.time() + seconds)


def get(url: str, pace: Pace | None = None, tries: int = 12) -> bytes | None:
    for i in range(tries):
        if pace:
            pace.wait()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "candles"}), timeout=90) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if pace and e.code == 429:  # Kalshi's limit counts every caller on this machine: all threads wait
                pace.hold(1 + i / 2)
            else:
                time.sleep(2**i)
        except OSError:
            time.sleep(2**i)
    return None


def fetch_quotes() -> None:
    """One-minute quotes in the shape of round one's table k (see getk.py), windows in a fixed random order."""
    (R5 / "raw").mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(R5 / "raw/k.db")
    c.executescript(
        "create table if not exists m(ticker text primary key,open_ts int,close_ts int,strike real,exp real,result text,vol real);"
        "create table if not exists k(ticker text,end_ts int,bc real,ac real,bh real,al real,vol real,primary key(ticker,end_ts)) without rowid;"
        "create table if not exists done(ticker text primary key);"
    )
    with sqlite3.connect(f"file:{LAB}/raw/k.db?mode=ro", uri=True) as q:
        c.executemany("insert or ignore into m values(?,?,?,?,?,?,?)", q.execute("select * from m where close_ts<=?", (OVERLAP_TO,)))
    c.commit()
    todo = c.execute("select ticker,open_ts,close_ts from m where ticker not in (select ticker from done) order by ticker").fetchall()
    np.random.default_rng(20261231).shuffle(todo)
    pace, t0 = Pace(4), time.time()
    num = lambda x, k: None if not x or x.get(k) is None else float(x[k])  # noqa: E731

    def one(w: tuple) -> tuple[str, bytes | None]:
        return w[0], get(f"{KALSHI}/historical/markets/{w[0]}/candlesticks?start_ts={w[1]}&end_ts={w[2]}&period_interval=1", pace)

    with ThreadPoolExecutor(4) as pool:
        for i in range(0, len(todo), 200):
            for t, b in pool.map(one, todo[i : i + 200]):
                if b is None:
                    continue
                rows = [
                    (t, x["end_period_ts"], num(x.get("yes_bid"), "close"), num(x.get("yes_ask"), "close"), num(x.get("yes_bid"), "high"), num(x.get("yes_ask"), "low"), num(x, "volume"))
                    for x in json.loads(b)["candlesticks"]
                ]
                c.executemany("insert or replace into k values(?,?,?,?,?,?,?)", rows)
                c.execute("insert or ignore into done values(?)", (t,))
            c.commit()
            print("quotes", i + 200, "of", len(todo), round(time.time() - t0), "s", flush=True)


def fetch_binance() -> None:
    """Dec 2025 to Feb 2026; March files are round one's own and are linked, not copied."""
    jobs = []
    for m in ("2025-12", "2026-01", "2026-02"):
        jobs += [
            (f"spot/monthly/klines/BTCUSDT/1s/BTCUSDT-1s-{m}.zip", "raw/bn1s"),
            (f"futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-{m}.zip", "raw/um"),
            (f"futures/um/monthly/premiumIndexKlines/BTCUSDT/1m/BTCUSDT-1m-{m}.zip", "raw/um/prem"),
        ]
        jobs += [(f"futures/um/monthly/klines/{s}USDT/1m/{s}USDT-1m-{m}.zip", "raw/um1m") for s in COINS]
    for d in np.arange("2025-12-09", "2026-03-18", dtype="datetime64[D]"):
        jobs += [(f"futures/um/daily/{k}/BTCUSDT/BTCUSDT-{k}-{d}.zip", f"raw/um/{k}") for k in ("metrics", "bookDepth")]

    def one(j: tuple[str, str]) -> None:
        p = R5 / j[1] / Path(j[0]).name
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists():
            return
        b = get(BINANCE + j[0])
        if b is None:
            print("missing", j[0], flush=True)
            return
        p.with_suffix(".part").write_bytes(b)
        p.with_suffix(".part").rename(p)

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, jobs))
    march = [LAB / "raw/bn1s/BTCUSDT-1s-2026-03.zip", LAB / "raw/um/BTCUSDT-fundingRate-2026-03.zip", LAB / "raw/um/prem/BTCUSDT-1m-2026-03.zip"]
    march += [LAB / f"raw/um/metrics/BTCUSDT-metrics-2026-03-{d}.zip" for d in (18, 19, 20)]
    for f in march:
        link = R5 / f.relative_to(LAB)
        link.parent.mkdir(parents=True, exist_ok=True)
        if not link.exists():
            link.symlink_to(f)
    print("binance files done", len(jobs), flush=True)


# ---------------------------------------------------------------- build


def table(f: Path, cols: list[int], names: str) -> np.ndarray:
    """Columns of a zipped Binance candle file, time in whole seconds first."""
    import pandas as pd

    z = zipfile.ZipFile(f)
    b = z.read(z.namelist()[0])
    d = pd.read_csv(io.BytesIO(b), header=0 if b[:4] == b"open" else None, usecols=cols, names=None).to_numpy(float)
    assert d.shape[1] == len(names.split()), f
    d[:, 0] = d[:, 0] // (10**6 if d[0, 0] > 1e14 else 10**3)
    return d


def build_seconds() -> None:
    """As build_seconds.py: a full grid of seconds, a second without a trade keeps the last price and has no volume."""
    n = OVERLAP_TO + 86400 - S0
    G = np.full((n, 6), np.nan)
    for m in ("2025-12", "2026-01", "2026-02", "2026-03"):
        d = table(R5 / f"raw/bn1s/BTCUSDT-1s-{m}.zip", [0, 2, 3, 4, 5, 8, 9], "t h l c v n tb")
        i = d[:, 0].astype(np.int64) - S0
        k = (i >= 0) & (i < n)
        G[i[k]] = d[k, 1:]
        print("seconds", m, int(k.sum()), flush=True)
    miss = np.isnan(G[:, 2])
    assert not miss[0]
    j = np.where(miss, 0, np.arange(n))
    np.maximum.accumulate(j, out=j)
    c = G[j, 2]
    G[miss, 3:] = 0
    G[miss, 0] = G[miss, 1] = c[miss]
    print("seconds without a row", int(miss.sum()), "of", n)
    (R5 / "out").mkdir(parents=True, exist_ok=True)
    for k, x in dict(c=c, v=G[:, 3].astype(np.float32), n=G[:, 4].astype(np.float32), tb=G[:, 5].astype(np.float32), h=G[:, 0], l=G[:, 1]).items():
        np.save(R5 / f"out/s_{k}.npy", x)


def build_minutes() -> None:
    """One-minute futures bars and the coarse book. The shared file starts on Mar 1 (bars) and Mar 18 (book); before that, our own files."""
    import pandas as pd

    z = np.load(SHARED / "binance_1min_10coins.npz")
    t = np.arange(1764547200, OVERLAP_TO + 86400, 60)  # from Dec 1 2025
    old = z["t"] < t[-1] + 60
    out: dict = dict(t=t)
    for s in COINS:
        G = np.full((len(t), 3), np.nan)
        for m in ("2025-12", "2026-01", "2026-02"):
            d = table(R5 / f"raw/um1m/{s}USDT-1m-{m}.zip", [0, 4, 5, 9], "t c v tb")
            G[(d[:, 0].astype(int) - t[0]) // 60] = d[:, 1:]
        G[(z["t"][old] - t[0]) // 60] = np.column_stack([z[f"{s}_{k}"][old] for k in ("c", "v", "tb")])
        print(s, "minutes missing", int(np.isnan(G[:, 0]).sum()), flush=True)
        out |= {f"{s}_{k}": G[:, i] for i, k in enumerate(("c", "v", "tb"))}
    D = [np.array([[0.0, 1.0, 1.0]])]  # a row at time 0, so that a window before the first book reads "too old" and not the last row
    for f in sorted((R5 / "raw/um/bookDepth").glob("*.zip")):
        q = zipfile.ZipFile(f)
        d = pd.read_csv(q.open(q.namelist()[0]))
        d.columns = ["ts", "pc", "q", "no"]
        d = d[d.pc.abs().round(2) == 0.2]
        if len(d):
            p = d.pivot_table(index="ts", columns="pc", values="q", aggfunc="last")
            D.append(np.column_stack([(pd.to_datetime(p.index) - pd.Timestamp(0)) // pd.Timedelta("1s"), p.to_numpy()]))
    k = z["d_t"] < t[-1]
    D.append(np.column_stack([z["d_t"][k], z["d_bid"][k], z["d_ask"][k]]))
    E = np.concatenate(D)
    E = E[np.unique(E[:, 0], return_index=True)[1]]
    print("book rows", len(E), "first", int(E[1, 0]), "missing", int(np.isnan(E).sum()))
    (R5 / "shared").mkdir(exist_ok=True)
    np.savez(R5 / "shared/binance_1min_10coins.npz", **out, d_t=E[:, 0].astype(np.int64), d_bid=E[:, 1], d_ask=E[:, 2])


def own_features():  # noqa: ANN201
    """features.py, unchanged, on our own files. Only its first second is set to ours. Runs in a process where LAB_DATA is our folder."""
    from . import features as F
    from .paths import DATA

    assert DATA == R5, "started without LAB_DATA"
    F.S0 = S0
    F.W = F.q.execute(
        "select ticker,open_ts,close_ts,strike from m where ticker in (select ticker from done) and close_ts-open_ts=900 and open_ts>=? order by open_ts",
        (S0 + 90000,),
    ).fetchall()
    return F


def in_own_folder(command: str) -> None:
    env = os.environ | dict(LAB_DATA=str(R5), LAB_SHARED=str(R5 / "shared"), OMP_NUM_THREADS="1")
    env.pop("LAB_OUT", None)
    subprocess.run([sys.executable, "-m", "research.lab.r2_r5", command], env=env, check=True)


def inputs() -> None:
    from .paths import MARKS

    F = own_features()
    for m in MARKS:
        F.build(m)


# ---------------------------------------------------------------- check


def compare_builds() -> None:
    """The two days that round one also has: our quotes and our 77 inputs against its own."""
    from .paths import MARKS

    with sqlite3.connect(f"file:{LAB}/raw/k.db?mode=ro", uri=True) as a, sqlite3.connect(R5 / "raw/k.db") as b:
        s = "select * from k where ticker in (select ticker from m where close_ts between ? and ?) order by ticker,end_ts"
        x, y = (set(q.execute(s, (OLDER_FROM, OVERLAP_TO)).fetchall()) for q in (a, b))
    print("quotes of both days: round one", len(x), "ours", len(y), "the same", len(x & y))
    for m in MARKS:
        p, q = np.load(LAB / f"out/feat_{m}.npz"), np.load(R5 / f"out/feat_{m}.npz")
        k = (p["close"] <= OVERLAP_TO).nonzero()[0]
        at = {str(t): i for i, t in enumerate(q["tick"])}
        i = np.array([at.get(str(t), -1) for t in p["tick"][k]])
        assert (p["names"] == q["names"]).all()
        d = np.abs(p["X"][k][i >= 0] - q["X"][i[i >= 0]])
        worst = d.max(0)
        print(m, "windows in both", int((i >= 0).sum()), "of", len(k), "largest difference", float(worst.max()), "inputs off by more than 0.001:", [str(p["names"][j]) for j in np.nonzero(worst > 1e-3)[0]])


def look_ahead(cuts: int = 36) -> None:
    """As timing.py, on the early windows: everything after a chosen second becomes nonsense, windows deciding by then must not change."""
    F = own_features()
    from . import timing
    from .paths import MARKS

    keep = {n: getattr(F, n) for n in "C V N TB H L LC R R5 MC MTB PM FR OI db_ da K PRV W cs".split()}
    true = {m: np.load(R5 / f"out/feat_{m}.npz") for m in MARKS}
    X = {m: z["X"] for m, z in true.items()}
    at = {m: {str(t): i for i, t in enumerate(z["tick"])} for m, z in true.items()}
    got: dict = {}
    F.np = type("np", (), {"__getattr__": lambda s, k: getattr(np, k), "savez_compressed": staticmethod(lambda f, **k: got.update(k))})()
    pick = np.random.default_rng(11).choice(len(keep["W"]) - 1200, cuts, replace=False) + 800
    total = np.zeros(4, int)
    for n, j in enumerate(sorted(pick)):
        mark = MARKS[n % len(MARKS)]
        cut = float(keep["W"][j][1] + 900 - 60 * mark)
        timing.spoil(cut, keep)
        F.W = [w for w in keep["W"] if cut - 7200 <= w[1] + 900 - 60 * mark <= cut + 3600]
        got.clear()
        F.build(mark)
        i = np.array([at[mark].get(str(t), -1) for t in got["tick"]])  # -1: unusable in truth, usable with the false quotes
        before = got["T"] <= cut
        same = (got["X"] == X[mark][i]).all(1) & (i >= 0)
        truth = true[mark]["T"]
        assert before.sum() == ((truth >= cut - 7200) & (truth <= cut)).sum()  # none has gone either
        total += [before.sum(), (~same[before]).sum(), (~before).sum(), (~same[~before]).sum()]
    print(cuts, "cuts: windows deciding by the cut", total[0], "changed", total[1], "| later windows", total[2], "changed", total[3])


# ---------------------------------------------------------------- learn and score

# Settled before the first result was seen.
VERSIONS = {"R5a": (True, False), "R5b": (False, True), "R5c": (True, True)}  # (early windows, all moments)
MAIN = ("k_logit", "fv", "z", "dist_bp", "lvol", "k_dlogit1", "r60", "r300", "r900", "tk60", "tk300")


def nearness(minutes: np.ndarray) -> np.ndarray:
    """How much a moment counts: 1 at 10 minutes left, 0.83 at 12, 0.7 at 7, 0.5 at 5, 0.3 at 3, 0.1 at 1."""
    return np.minimum(minutes, 10) / np.maximum(minutes, 10)


def pool(early: bool, moments: bool) -> dict:
    """All rows a version may learn from: X, y, T, minutes left. The same 77 inputs for every moment."""
    from . import data
    from .paths import MARKS, PRIMARY, SPLIT

    with sqlite3.connect(R5 / "raw/k.db") as q:
        result = dict(q.execute("select ticker,result from m where close_ts<?", (OLDER_FROM,)))
    L = []
    for m in MARKS if moments else (PRIMARY,):
        d = data.load(m)
        assert d["close"].max() <= SPLIT
        L.append((d["X"], d["y"], d["T"], np.full(len(d["y"]), float(m))))
        if early:
            z = np.load(R5 / f"out/feat_{m}.npz")
            assert [str(n) for n in z["names"]] == d["names"]
            k = z["close"] < OLDER_FROM
            y = np.array([result[str(t)] == "yes" for t in z["tick"][k]], float)
            L.append((z["X"][k].astype(float), y, z["T"][k], np.full(int(k.sum()), float(m))))
    return dict(zip(("X", "y", "T", "minutes"), (np.concatenate(x) for x in zip(*L, strict=True)), strict=True))


def widen(X: np.ndarray, minutes: np.ndarray, names: list[str]) -> tuple[np.ndarray, list[str]]:
    """Adds the minutes left (0 at 10 minutes) and its products with the main inputs, all 0 at 10 minutes left."""
    u = np.log(minutes / 10)
    return np.column_stack([X, u, X[:, [names.index(n) for n in MAIN]] * u[:, None]]), [*names, "left", *(f"{n}*left" for n in MAIN)]


def fit_ridge(Z: np.ndarray, y: np.ndarray, w: np.ndarray, names: list[str], cols: list[str], c: float) -> dict:
    """models.fit_ridge with weights."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler

    A = Z[:, [names.index(n) for n in cols]]
    s = StandardScaler().fit(A, sample_weight=w)
    m = LogisticRegression(alpha=1 / c, max_iter=1000).fit(np.clip(s.transform(A), -5, 5), y, sample_weight=w)
    return dict(kind="ridge", cols=cols, mean=s.mean_, scale=s.scale_, coef=m.coef_[0], intercept=float(m.intercept_[0]))


def forecast_moments(tr: dict, X: np.ndarray, names: list[str], threads: int = 1) -> tuple[np.ndarray, np.ndarray]:
    """blend-1's three parts learned from the rows of all moments, asked at 10 minutes left; second, the small model on price and fair value."""
    import lightgbm as lgb

    from . import models

    y, w = tr["y"], nearness(tr["minutes"])
    Z, more = widen(tr["X"], tr["minutes"], names)
    Q, _ = widen(X, np.full(len(X), 10.0), names)
    base = [*models.BASE, "left", *(f"{n}*left" for n in models.BASE)]
    ask = lambda cols, c: models.ridge_logit(fit_ridge(Z, y, w, more, cols, c), Q, more)  # noqa: E731
    start = fit_ridge(Z, y, w, more, ["k_logit", "left", "k_logit*left"], 1000.0)  # the trees start from Kalshi's price, as in blend-1
    cols = [*names, "left"]
    j = [more.index(n) for n in cols]
    rows_a_window = w.sum() / w[tr["minutes"] == 10].sum()
    p = models.GBM | dict(num_threads=threads, min_data_in_leaf=round(200 * rows_a_window))
    trees = np.zeros(len(X))
    for s in models.SEEDS:
        g = lgb.train(p | dict(seed=s), lgb.Dataset(Z[:, j], y, weight=w, init_score=models.ridge_logit(start, Z, more)), models.ROUNDS)
        trees += g.predict(Q[:, j], raw_score=True) / len(models.SEEDS)
    parts = [ask(more, 0.003), models.ridge_logit(start, Q, more) + trees, ask(base, 100.0)]
    return models.sigmoid(np.mean(parts, 0)), models.sigmoid(ask(base, 0.02))


def forecast(tr: dict, X: np.ndarray, names: list[str], moments: bool, threads: int = 1) -> tuple[np.ndarray, np.ndarray]:
    from . import models

    if moments:
        return forecast_moments(tr, X, names, threads)
    full = models.predict(models.fit_candidate(tr["X"], tr["y"], names, threads), X, names)
    return full, models.sigmoid(models.ridge_logit(models.fit_ridge(tr["X"], tr["y"], names, models.BASE, 0.02), X, names))


def before(p: dict, second: float) -> dict:
    k = p["T"] < second
    return {n: v[k] for n, v in p.items()}


def evaluate(idea: str) -> dict:
    """round2.evaluate with other rows to learn from instead of other columns: same folds, scored windows, day draws and verdict rule."""
    from . import data, stats
    from .paths import PRIMARY
    from .round2 import _versus
    from .walk import FOLDS

    early, moments = VERSIONS[idea]
    d, more = data.load(PRIMARY), pool(early, moments)
    X, y, T, mid, names = d["X"], d["y"], d["T"], d["mid"], d["names"]
    P = {k: np.full(len(y), np.nan) for k in ("blend1", "blend1_plus", "price_fv", "price_fv_plus")}
    learned = []
    for a, b in FOLDS:
        tr, te = T < a - 86400, (T >= a) & (T < b)
        P["blend1"][te], P["price_fv"][te] = forecast(dict(X=X[tr], y=y[tr]), X[te], names, False)
        big = before(more, a - 86400)
        P["blend1_plus"][te], P["price_fv_plus"][te] = forecast(big, X[te], names, moments)
        learned.append([int(tr.sum()), int((big["minutes"] == PRIMARY).sum()), len(big["y"])])
        print(idea, "windows before, windows now, rows now", learned[-1], flush=True)
    q = np.isfinite(P["blend1"])
    y, T, mid, P = y[q], T[q], mid[q], {k: v[q] for k, v in P.items()}
    w = stats.Days(T)
    R = dict(
        idea=idea,
        early_windows=early,
        all_moments=moments,
        learned_per_month=learned,
        windows_scored=int(q.sum()),
        days=len(w.u),
        right={k: 100 * float(stats.correct(v, y).mean()) for k, v in {"kalshi": mid, **P}.items()},
        error={k: float(stats.brier(v, y).mean()) for k, v in {"kalshi": mid, **P}.items()},
        full_against_blend1=_versus(P["blend1"], P["blend1_plus"], y, w),
        full_against_kalshi=_versus(mid, P["blend1_plus"], y, w),
        small_against_price_fv=_versus(P["price_fv"], P["price_fv_plus"], y, w),
        small_against_kalshi=_versus(mid, P["price_fv_plus"], y, w),
    )
    ok = lambda v: (  # noqa: E731
        R["full_against_blend1"][f"error_range_{v}"][1] < 0
        and R["full_against_kalshi"][f"error_range_{v}"][1] < 0
        and R["full_against_blend1"]["points"] >= 0
    )
    R["verdict"] = "goes on" if ok("99.3") else "lead" if ok("95") else "ends"
    out = R5 / "out/r2"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{idea}.json").write_text(json.dumps(R, indent=1) + "\n")
    np.savez_compressed(out / f"{idea}.npz", tick=d["tick"][q], T=T, y=y, mid=mid, **P)
    return R


def check_learning() -> None:
    """Without a look at any score: does the weighted code give blend-1 back when it only sees the 10-minute rows, and do results
    or inputs from one day before the month on leave the forecast untouched?"""
    from . import data
    from .walk import FOLDS

    d, (a, b) = data.load(10), FOLDS[0]
    tr, te = d["T"] < a - 86400, (d["T"] >= a) & (d["T"] < b)
    own = dict(X=d["X"][tr], y=d["y"][tr], minutes=np.full(int(tr.sum()), 10.0))
    for n, p, q in zip(("blend-1", "small"), forecast(own, d["X"][te], d["names"], False), forecast(own, d["X"][te], d["names"], True), strict=True):
        print(n, "against the weighted code on the same rows: mean and largest difference", float(np.abs(p - q).mean()), float(np.abs(p - q).max()))
    p = pool(True, True)
    late, g = p["T"] >= a - 86400, np.random.default_rng(3)
    bad = p | dict(y=np.where(late, g.integers(0, 2, len(late)), p["y"]), X=np.where(late[:, None], p["X"] * g.uniform(-3, 3, p["X"].shape), p["X"]))
    x, z = (forecast(before(v, a - 86400), d["X"][te], d["names"], True) for v in (p, bad))
    print("rows from the day before May on:", int(late.sum()), "spoiled; forecasts changed:", int((x[0] != z[0]).sum() + (x[1] != z[1]).sum()), "of", 2 * int(te.sum()))
    print("rows per moment and in the early part", {int(m): (int((p["minutes"] == m).sum()), int(((p["minutes"] == m) & (p["T"] < OLDER_FROM - 900)).sum())) for m in np.unique(p["minutes"])})


def main(command: str) -> None:
    if command == "fetch":
        fetch_binance()
        fetch_quotes()
    elif command == "build":
        build_seconds()
        build_minutes()
        in_own_folder("inputs")
    elif command == "check":
        compare_builds()
        in_own_folder("look_ahead")
        check_learning()
    elif command == "evaluate":
        for idea in VERSIONS:
            print(json.dumps(evaluate(idea), indent=1), flush=True)
    elif command in ("inputs", "look_ahead"):  # started by in_own_folder
        globals()[command]()
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
