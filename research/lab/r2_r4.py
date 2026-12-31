"""Round two, idea R4: a model of Bitcoin's next ten minutes, learned from one-minute candles since Jan 1 2021.

It learns the move from the decision second T to the average price of the minute T+9 to T+10 min, in units of the volatility known at T.
Settings are chosen on 2025 (trained on 2021 to 2024), checked once on Jan 1 to Mar 17 2026, then the models are fitted on everything
up to Mar 17 2026 and locked. The first Kalshi window is of Mar 18 2026, so the models never saw a scored minute.

Run from the repo folder, in this order: /home/user/venv/bin/python -m research.lab.r2_r4 STEP
  fetch   monthly candle files (Bitcoin spot and futures, ETH spot; Jan 2021 to Aug 2026), about 450 MB
  build   the candle table and the inputs, one row per minute
  choose  settings on 2025, then the one check on Jan 1 to Mar 17 2026
  lock    fit on all minutes up to Mar 17 2026, save models and the forecasts for the older Kalshi windows
  check   proof that nothing after T is used
  score   versions a, b and c through round2.evaluate
  need    how much of the next ten minutes must be foretold to be right 73.3 times in 100
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
import urllib.request
import zipfile
from datetime import UTC, datetime

import lightgbm as lgb
import numpy as np
import pandas as pd

from .paths import DATA, PRIMARY, SPLIT

OUT = DATA / "r2/r4"
HOST = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision/data"
SERIES = {
    "spot_BTC": "spot/monthly/klines/BTCUSDT",
    "um_BTC": "futures/um/monthly/klines/BTCUSDT",
    "spot_ETH": "spot/monthly/klines/ETHUSDT",
}
FIELDS = ("o", "h", "l", "c", "v", "n", "tb")
AHEAD = 10  # the target is the average price of the 10th minute after T
SPAN = np.sqrt((60 * PRIMARY - 60 + 20.33) / 60)  # square root of the minutes of movement in that target, as in features.py
DAY, HISTORY = 1440, 2 * 1440


def unix(*a: int) -> int:
    return int(datetime(*a, tzinfo=UTC).timestamp())


START, END_TRAIN, END = unix(2021, 1, 1), unix(2026, 3, 18), SPLIT  # nothing after END is ever read


def fetch() -> None:
    for key, path in SERIES.items():
        for m in pd.period_range("2021-01", "2026-08", freq="M"):
            f = OUT / "raw" / key / f"{m}.zip"
            f.parent.mkdir(parents=True, exist_ok=True)
            for k in range(5):
                if f.exists():
                    break
                try:
                    u = f"{HOST}/{path}/1m/{path.rsplit('/', 1)[1]}-1m-{m}.zip"
                    b = urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "candles"}), timeout=120).read()
                    f.with_suffix(".part").write_bytes(b)
                    f.with_suffix(".part").rename(f)
                except OSError as e:
                    print("retry", key, m, e, flush=True)
                    time.sleep(2 * (k + 1))
        print(key, len(list((OUT / "raw" / key).glob("*.zip"))), "files", flush=True)


def candles(key: str) -> dict[str, np.ndarray]:
    """One value per minute from START to END. A missing minute repeats the last close with no volume and is marked in `gap`."""
    parts = []
    for f in sorted((OUT / "raw" / key).glob("*.zip")):
        with zipfile.ZipFile(f) as z, z.open(z.namelist()[0]) as h:
            head = not h.peek(1)[:1].isdigit()
            parts.append(pd.read_csv(h, header=0 if head else None, usecols=[0, 1, 2, 3, 4, 5, 8, 9], names=["t", *FIELDS]).to_numpy(float))
    a = np.concatenate(parts)
    t = np.where(a[:, 0] > 1e14, a[:, 0] / 1e6, a[:, 0] / 1e3)  # microseconds in spot files from Jan 2025, milliseconds before
    ok = (t >= START) & (t < END) & (t % 60 == 0)
    i, a = ((t[ok] - START) // 60).astype(int), a[ok, 1:]
    n = (END - START) // 60
    d = {k: np.full(n, np.nan) for k in FIELDS}
    for j, k in enumerate(FIELDS):
        d[k][i] = a[:, j]
    gap = np.isnan(d["c"])
    c = pd.Series(d["c"]).ffill().bfill().to_numpy()
    for k in FIELDS:
        d[k] = np.where(gap, c if k in "ohlc" else 0.0, d[k])
    return d | dict(gap=gap)


def run_length(up: np.ndarray, cap: int) -> np.ndarray:
    """How many candles in a row had the color of the last one, with its sign, at most `cap`."""
    s, r = np.where(up, 1, -1), np.ones(len(up))
    for k in range(1, cap):
        same = np.r_[np.zeros(k, bool), s[k:] == s[:-k]]
        r += same & (r == k)
    return s * r


def inputs(d: dict[str, dict[str, np.ndarray]], t0: int) -> tuple[np.ndarray, list[str], np.ndarray]:
    """Row i is what is known when candle i has closed, at T = t0 + 60 (i + 1). Every sum and extreme looks back only.
    `t0` is the opening second of the first candle. Returns inputs, names, and the volatility of one minute known at T."""
    b, f, e = d["spot_BTC"], d["um_BTC"], d["spot_ETH"]
    n = len(b["c"])
    T = t0 + 60 * (np.arange(n) + 1)

    def total(x: np.ndarray, w: int) -> np.ndarray:
        s = np.cumsum(x)
        return s - np.r_[np.full(min(w, n), 0.0), s[:-w]]

    def move(p: np.ndarray, w: int) -> np.ndarray:
        return p - np.r_[np.full(min(w, n), p[0]), p[:-w]]

    def vol(p: np.ndarray) -> tuple[np.ndarray, dict[int, np.ndarray]]:
        r2 = move(p, 1) ** 2
        v = {w: np.maximum(total(r2, w) / w, 1e-10) for w in (15, 60, 240, DAY)}
        return np.sqrt(0.4 * v[15] + 0.4 * v[60] + 0.2 * v[240]), v

    B, U, E = (np.log(x["c"]) for x in (b, f, e))
    (vb, v), (ve, _) = vol(B), vol(E)
    F: dict[str, np.ndarray] = {}
    for w in (1, 2, 3, 5, 10, 15, 30, 60, 120, 240):
        F[f"move{w}"] = np.clip(move(B, w) / (vb * np.sqrt(w)), -8, 8)
    for name, x, ws in (("spot", b, (1, 3, 5, 15, 30, 60)), ("fut", f, (1, 5, 15, 60))):
        usual = np.maximum(total(x["v"], DAY) / DAY, 1e-9)
        for w in ws:
            q, buy = total(x["v"], w), total(x["tb"], w)
            F[f"{name}_buy{w}"] = np.where(q > 1e-6, 2 * buy / np.maximum(q, 1e-6) - 1, 0)
            if w != 3 and w != 30:
                F[f"{name}_flow{w}"] = np.clip((2 * buy - q) / (usual * w), -5, 5)
                F[f"{name}_volume{w}"] = np.log(np.maximum(q / (usual * w), 1e-3))
    F["trades5"] = np.log(np.maximum(total(b["n"], 5) / np.maximum(total(b["n"], DAY) / DAY * 5, 1e-9), 1e-3))
    F["vol"], F["vol_15_240"], F["vol_60_day"] = np.log(vb), np.log(v[15] / v[240]) / 2, np.log(v[60] / v[DAY]) / 2
    for w in (5, 15, 60, DAY):
        hi, lo = (getattr(pd.Series(b[k]).rolling(w, min_periods=1), g)().to_numpy() for k, g in (("h", "max"), ("l", "min")))
        F[f"place{w}"] = np.where(hi > lo, 2 * (b["c"] - lo) / np.maximum(hi - lo, 1e-9) - 1, 0)
        if w >= 60:
            F[f"width{w}"] = np.log(np.maximum(np.log(hi / lo), 1e-6) / (vb * np.sqrt(w)))
    F["run1"] = run_length(b["c"] >= b["o"], 8)
    for m in (5, 15):  # candles of the clock; the last one that has closed at T
        k = T // (60 * m)
        first = k[0]
        close = np.full(k[-1] - first + 2, B[0])
        at = T % (60 * m) == 0
        close[k[at] - first] = B[at]
        r = run_length(np.diff(close, prepend=close[0]) >= 0, 6)
        F[f"run{m}"] = r[k - first]
    for w in (1, 5, 15, 60):
        F[f"eth_ahead{w}"] = np.clip(move(E, w) / (ve * np.sqrt(w)), -8, 8) - F[f"move{w}"]
    basis = U - B
    F["basis"] = np.clip((basis - total(basis, DAY) / DAY) / vb, -10, 10)
    for w in (1, 5, 15):
        F[f"fut_ahead{w}"] = np.clip(move(basis, w) / vb, -5, 5)
    h = T % 86400 / 3600
    F["hour_sin"], F["hour_cos"], F["hour"] = np.sin(h / 12 * np.pi), np.cos(h / 12 * np.pi), np.floor(h)
    F["weekday"] = (T // 86400 + 3) % 7
    F["weekend"] = (F["weekday"] >= 5).astype(float)
    F["quarter_minute"] = T // 60 % 15
    return np.stack([np.asarray(x, np.float32) for x in F.values()], 1), list(F), vb


def targets(b: dict[str, np.ndarray], vb: np.ndarray) -> np.ndarray:
    """The move from the close of candle i to the average price of candle i+10, in volatility units, at most 4. NaN near a gap."""
    a = np.log((b["o"] + b["h"] + b["l"] + b["c"]) / 4)
    y = np.full(len(vb), np.nan)
    y[:-AHEAD] = np.clip((a[AHEAD:] - np.log(b["c"][:-AHEAD])) / (vb[:-AHEAD] * SPAN), -4, 4)
    g = np.r_[0, np.cumsum(b["gap"])]
    i = np.arange(len(vb))
    bad = g[np.minimum(i + 1 + AHEAD, len(vb))] - g[np.maximum(i - 239, 0)] > 0
    return np.where(bad, np.nan, y)


def build() -> None:
    d = {k: candles(k) for k in SERIES}
    for k, x in d.items():
        print(k, len(x["c"]), "minutes, missing", int(x["gap"].sum()), "no volume", int((x["v"] == 0).sum()))
    n, block = (END - START) // 60, 300_000
    vb = np.zeros(n)
    for a in range(0, n, block):  # in pieces with their own look-back, to stay small in memory
        b, back = min(a + block, n), min(a, HISTORY)
        x, names, v = inputs({k: {q: w[a - back : b] for q, w in s.items()} for k, s in d.items()}, START + 60 * (a - back))
        X = np.lib.format.open_memmap(OUT / "X.npy", "w+" if a == 0 else "r+", np.float32, (n, len(names)) if a == 0 else None)
        X[a:b], vb[a:b] = x[back:], v[back:]
        X.flush()
    y = targets(d["spot_BTC"], vb)
    y[:HISTORY] = np.nan
    np.savez(OUT / "y.npz", y=y.astype(np.float32), names=np.array(names), vol=vb)
    np.savez(OUT / "candles.npz", **{f"{k}.{q}": v for k, x in d.items() for q, v in x.items()})
    print(
        X.shape,
        "inputs finite",
        all(bool(np.isfinite(X[a : a + block]).all()) for a in range(0, n, block)),
        "targets",
        int(np.isfinite(y).sum()),
        "spread of target",
        float(np.nanstd(y)),
    )


def table() -> tuple[np.ndarray, np.ndarray, list[str], np.ndarray]:
    z = np.load(OUT / "y.npz")
    X = np.load(OUT / "X.npy", mmap_mode="r")
    return X, z["y"], [str(s) for s in z["names"]], START + 60 * (np.arange(len(X)) + 1)


def rows(T: np.ndarray, y: np.ndarray, a: int, b: int) -> np.ndarray:
    """Minutes from a on whose target is complete before b."""
    return np.flatnonzero((T >= a) & (T + 60 * AHEAD <= b) & np.isfinite(y))


def fit_line(X: np.ndarray, y: np.ndarray, i: np.ndarray, penalties: tuple[float, ...]) -> list[dict]:
    """The straight model: least squares with a penalty, summed in pieces to stay small in memory."""
    k = X.shape[1]
    s = np.asarray(X[i[::20]], float)
    m, sd = s.mean(0), s.std(0) + 1e-9
    A, c = np.zeros((k, k)), np.zeros(k)
    for j in np.array_split(i, max(1, len(i) // 200_000)):
        Z = np.clip((X[j] - m) / sd, -5, 5)
        A += Z.T @ Z
        c += Z.T @ y[j]
    return [dict(mean=m.tolist(), scale=sd.tolist(), coef=np.linalg.solve(A + p * np.eye(k), c).tolist(), penalty=p) for p in penalties]


def line(m: dict, X: np.ndarray) -> np.ndarray:
    return np.clip((X - np.array(m["mean"])) / np.array(m["scale"]), -5, 5) @ np.array(m["coef"])


def explained(y: np.ndarray, f: np.ndarray) -> float:
    """Share of the variance explained, in percent, against the forecast "no move"."""
    return 100 * float(1 - np.sum((y - f) ** 2) / np.sum(y**2))


def report(y: np.ndarray, f: np.ndarray, T: np.ndarray, draws: int = 2000) -> dict:
    """Share explained and how often the sign is right, with 95% ranges from whole days drawn with replacement."""
    y, f = y.astype(float), f.astype(float)
    day = T // 86400 - T[0] // 86400
    s = np.stack([np.bincount(day, x) for x in ((y - f) ** 2, y**2, (np.sign(f) == np.sign(y)) * 1.0, np.ones(len(y)))])
    w = np.random.default_rng(20261231).multinomial(s.shape[1], np.full(s.shape[1], 1 / s.shape[1]), draws) @ s.T
    q = T % 900 == 300
    return dict(
        minutes=len(y),
        explained_pct=explained(y, f),
        explained_range=np.percentile(100 * (1 - w[:, 0] / w[:, 1]), [2.5, 97.5]).tolist(),
        sign_right_pct=100 * float(np.mean(np.sign(f) == np.sign(y))),
        sign_range=np.percentile(100 * w[:, 2] / w[:, 3], [2.5, 97.5]).tolist(),
        at_kalshi_minutes=dict(
            minutes=int(q.sum()), explained_pct=explained(y[q], f[q]), sign_right_pct=100 * float(np.mean(np.sign(f[q]) == np.sign(y[q])))
        ),
        spread_of_forecast=float(f.std()),
    )


TREES = dict(
    objective="regression",
    learning_rate=0.03,
    feature_fraction=0.5,
    bagging_fraction=0.5,
    bagging_freq=1,
    lambda_l2=100,
    max_bin=63,
    num_threads=1,
    seed=1,
    verbose=-1,
)
GRID = (  # written down before the first fit
    dict(num_leaves=7, min_data_in_leaf=5000, since=2021),
    dict(num_leaves=31, min_data_in_leaf=5000, since=2021),
    dict(num_leaves=63, min_data_in_leaf=20000, since=2021),
    dict(num_leaves=31, min_data_in_leaf=5000, since=2023),
)
PENALTIES = (1e2, 1e4, 1e5, 1e6)


def fit_trees(X: np.ndarray, y: np.ndarray, i: np.ndarray, names: list[str], s: dict, rounds: int) -> lgb.Booster:
    p = TREES | {k: v for k, v in s.items() if k != "since"}
    return lgb.train(p, lgb.Dataset(X[i], y[i], feature_name=names, params=p), rounds)


def choose() -> None:
    X, y, names, T = table()
    te, new = rows(T, y, unix(2025, 1, 1), unix(2026, 1, 1)), rows(T, y, unix(2026, 1, 1), END_TRAIN)
    Xt = X[te]
    R: dict = dict(trees=[], line=[])
    steps = range(25, 601, 25)
    best = (-9.0, None, 0)
    for s in GRID:
        t = time.time()
        g = fit_trees(X, y, rows(T, y, unix(s["since"], 1, 1), unix(2025, 1, 1)), names, s, max(steps))
        f, curve = np.zeros(len(te)), []
        for a in steps:
            f += g.predict(Xt, start_iteration=a - 25, num_iteration=25, num_threads=1)
            curve.append(explained(y[te], f))
        k = int(np.argmax(curve))
        R["trees"].append(s | dict(rounds=steps[k], explained_2025=curve[k], curve=curve))
        print(s, steps[k], round(curve[k], 3), np.round(curve[::4], 3), f"{time.time() - t:.0f} s", flush=True)
        if curve[k] > best[0]:
            best = (curve[k], s, steps[k])
            g.save_model(OUT / "trees_to_2024.txt")
    top = (-9.0, None, 0.0)
    for since in (2021, 2023):
        for m in fit_line(X, y, rows(T, y, unix(since, 1, 1), unix(2025, 1, 1)), PENALTIES):
            e = explained(y[te], line(m, Xt))
            R["line"].append(dict(since=since, penalty=m["penalty"], explained_2025=e))
            print("line", since, m["penalty"], round(e, 3), flush=True)
            if e > top[0]:
                top = (e, since, m["penalty"])
                keep = m
    R["chosen"] = dict(trees=best[1] | dict(rounds=best[2]), line=dict(since=top[1], penalty=top[2]))
    g = lgb.Booster(model_file=OUT / "trees_to_2024.txt")
    fg, fl = g.predict(Xt, num_iteration=best[2], num_threads=1), line(keep, Xt)
    R["on_2025"] = {k: report(y[te], v, T[te]) for k, v in dict(trees=fg, line=fl, mean=(fg + fl) / 2).items()}
    # the one check: same settings, trained up to the end of 2025
    g = fit_trees(X, y, rows(T, y, unix(best[1]["since"], 1, 1), unix(2026, 1, 1)), names, best[1], best[2])
    m = fit_line(X, y, rows(T, y, unix(top[1], 1, 1), unix(2026, 1, 1)), (top[2],))[0]
    fg, fl = g.predict(X[new], num_threads=1), line(m, X[new])
    R["on_2026_to_mar17"] = {k: report(y[new], v, T[new]) for k, v in dict(trees=fg, line=fl, mean=(fg + fl) / 2).items()}
    (OUT / "choose.json").write_text(json.dumps(R, indent=1))
    print(json.dumps({k: R[k] for k in ("chosen", "on_2025", "on_2026_to_mar17")}, indent=1))


def window_seconds() -> tuple[np.ndarray, np.ndarray]:
    """Tickers and decision seconds of the older windows. Results are not read here."""
    z = np.load(DATA / f"out/feat_{PRIMARY}.npz")
    q = z["close"] <= SPLIT
    return z["tick"][q], z["T"][q].astype(int)


def lock() -> None:
    X, y, names, T = table()
    c = json.loads((OUT / "choose.json").read_text())["chosen"]
    g = fit_trees(
        X,
        y,
        rows(T, y, unix(c["trees"]["since"], 1, 1), END_TRAIN),
        names,
        {k: v for k, v in c["trees"].items() if k != "rounds"},
        c["trees"]["rounds"],
    )
    m = fit_line(X, y, rows(T, y, unix(c["line"]["since"], 1, 1), END_TRAIN), (c["line"]["penalty"],))[0] | dict(names=names)
    g.save_model(OUT / "trees.txt")
    (OUT / "line.json").write_text(json.dumps(m))
    tick, Tw = window_seconds()
    i = (Tw - START) // 60 - 1  # the last candle that has closed at T
    assert (T[i] == Tw).all() and Tw.min() > END_TRAIN
    gap = np.load(OUT / "candles.npz")["spot_BTC.gap"]
    np.savez(OUT / "forecasts.npz", tick=tick, T=Tw, trees=g.predict(X[i], num_threads=1), line=line(m, X[i]))
    print(len(tick), "windows; last candle missing in", int(gap[i].sum()))
    gain = pd.Series(g.feature_importance("gain"), names).sort_values(ascending=False)
    print("most used by the trees", (100 * gain / gain.sum()).round(1).head(12).to_dict())
    print(
        "largest weights of the straight model",
        pd.Series(m["coef"], names).sort_values(key=abs, ascending=False).round(4).head(12).to_dict(),
    )
    print({f.name: hashlib.sha256(f.read_bytes()).hexdigest()[:16] for f in (OUT / "trees.txt", OUT / "line.json", OUT / "forecasts.npz")})


def check(draws: int = 300) -> None:
    """For random windows: replace every candle that opens at or after T by nonsense and compute the inputs again."""
    z = np.load(OUT / "candles.npz")
    X, _, names, _ = table()
    f = np.load(OUT / "forecasts.npz")
    g, m = lgb.Booster(model_file=OUT / "trees.txt"), json.loads((OUT / "line.json").read_text())
    rng = np.random.default_rng(20261231)
    c = {k: z[k] for k in z.files}
    worst, worst_forecast, moved = 0.0, 0.0, 0
    for w in rng.choice(len(f["tick"]), draws, replace=False):
        i = (int(f["T"][w]) - START) // 60 - 1
        a = i - HISTORY + 1
        for one_too_far in (0, 1):  # with 1 the last known candle is spoiled too: the check has to notice that
            d: dict[str, dict[str, np.ndarray]] = {k: {} for k in SERIES}
            for k, v in c.items():
                s, q = k.split(".")
                x = v[a : i + 60].copy()
                if q != "gap":
                    x[HISTORY - one_too_far :] *= rng.uniform(0.5, 2, len(x) - HISTORY + one_too_far)
                d[s][q] = x
            r = inputs(d, START + 60 * a)[0][HISTORY - 1]
            gap = float(np.abs(r - X[i]).max())
            if one_too_far:
                moved += gap > 1e-2
            else:
                worst = max(worst, gap)
                worst_forecast = max(worst_forecast, abs(g.predict(r[None])[0] - f["trees"][w]), abs(line(m, r[None])[0] - f["line"][w]))
    print(f"{draws} windows, everything after T spoiled: largest change of an input {worst:.1e}, of a forecast {worst_forecast:.1e}")
    print(f"power of the check: spoiling the last known candle as well changed the inputs in {moved} of {draws} windows")
    s = np.load(DATA / "out/s_c.npy", mmap_mode="r")
    t = f["T"] - 1773532800
    p = c["spot_BTC.c"][(f["T"] - START) // 60 - 1]
    print(
        "close of the last candle = last trade before T in the one-second file:", int(np.sum(np.abs(s[t - 1] / p - 1) < 1e-7)), "of", len(p)
    )


def score() -> None:
    from . import data, round2

    f = np.load(OUT / "forecasts.npz")
    d = data.load(PRIMARY)
    assert (d["tick"] == f["tick"]).all()
    near = np.exp(-(d["X"][:, d["names"].index("z")] ** 2) / 2)
    versions = {
        "R4a": (["next10_trees"], [f["trees"]], "forecast of the trees alone"),
        "R4b": (["next10_trees", "next10_line"], [f["trees"], f["line"]], "trees and straight model"),
        "R4c": (
            ["next10_trees", "next10_trees_near"],
            [f["trees"], f["trees"] * near],
            "trees, and trees times how close Bitcoin is to the line",
        ),
    }
    for k, (cols, v, note) in versions.items():
        print(json.dumps(round2.evaluate(k, f["tick"], np.column_stack(v), cols, threads=1, note=note), indent=1), flush=True)


def need(draws: int = 200) -> None:
    """Older windows with their own distance to the line at T and their own move after it (Binance seconds, volatility units).
    A forecast that foretells the share s of the variance is drawn as s*move + noise with the right size; the side is distance + forecast."""
    from . import data

    d = data.load(PRIMARY)
    s = np.load(DATA / "out/s_c.npy", mmap_mode="r")[: SPLIT - 1773532800]
    c = np.r_[0.0, np.cumsum(s, dtype=float)]
    i, end = (d["T"] - 1773532800).astype(int), (d["close"] - 1773532800).astype(int)
    z = d["X"][:, d["names"].index("z")]
    dist = d["X"][:, d["names"].index("dist_bp")] / 1e4
    unit = np.exp(d["X"][:, d["names"].index("lvol")]) / 1e4 * np.sqrt(60 * PRIMARY - 60 + 20.33)
    move = (np.log((c[end] - c[end - 60]) / 60) - np.log(s[i - 1])) / unit
    zz = dist / unit
    rng = np.random.default_rng(20261231)
    seen = d["T"] >= unix(2026, 5, 1)
    R = {}
    shares = np.r_[0, 0.001, 0.0025, 0.005, 0.01, 0.02, np.arange(0.03, 0.31, 0.01)]
    for name, q in (("all older windows", np.ones(len(z), bool)), ("May to August", seen)):
        a, m = zz[q], move[q]
        sd = np.sqrt(np.mean(m**2))
        truth = {"judged by Binance": a + m >= 0, "judged by Kalshi's result": d["y"][q] == 1}
        curve: dict[str, list[float]] = {k: [] for k in truth}
        for v in shares:
            calls = [a + v * m + np.sqrt(v * (1 - v)) * sd * rng.normal(size=len(m)) >= 0 for _ in range(draws if v else 1)]
            for k, up in truth.items():
                curve[k].append(100 * float(np.mean([np.mean(c == up) for c in calls])))
        for k, up in truth.items():
            R[f"{name}, {k}"] = dict(
                windows=int(q.sum()),
                spread_of_move=float(sd),
                share_for_73_3=float(np.interp(73.3, curve[k], 100 * shares)),
                right_at_share={f"{100 * v:.2f}": round(c, 2) for v, c in zip(shares, curve[k], strict=True)},
            )
        R[f"{name}, Binance and Kalshi agree"] = 100 * float(np.mean(truth["judged by Binance"] == truth["judged by Kalshi's result"]))
    print(json.dumps(R, indent=1))
    (OUT / "need.json").write_text(json.dumps(R, indent=1))


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for step in sys.argv[1:]:
        dict(fetch=fetch, build=build, choose=choose, lock=lock, check=check, score=score, need=need)[step]()
