"""Further ideas from the sources, tried on older windows only and after the candidate was frozen, so none of them can change it.
python -m research.lab.extra"""

from __future__ import annotations

import json

import numpy as np
from sklearn.isotonic import IsotonicRegression

from . import data, models, money, stats
from .paths import DATA, SHARED
from .walk import FOLDS

BASE = list(models.BASE)


def folds(d: dict, f) -> np.ndarray:
    p = np.full(len(d["y"]), np.nan)
    for a, b in FOLDS:
        te = (d["T"] >= a) & (d["T"] < b)
        p[te] = f(np.flatnonzero(d["T"] < a - 86400), np.flatnonzero(te))
    return p


def ridge_with(d: dict, extra: np.ndarray, names: list[str], c: float = 0.02):
    X, N = np.c_[d["X"], extra], d["names"] + names

    def f(tr: np.ndarray, te: np.ndarray) -> np.ndarray:
        return models.sigmoid(models.ridge_logit(models.fit_ridge(X[tr], d["y"][tr], N, BASE + names, c), X[te], N))
    return f


def candle_inputs(d: dict) -> tuple[np.ndarray, dict]:
    z = np.load(SHARED / "binance_1min_10coins.npz")
    t, M0 = z["t"], int(z["t"][0])
    j = ((d["T"] - 60 - M0) // 60).astype(int)
    lc = {k: np.log(z[k + "_c"].astype(float)) for k in ("BTC", "ETH", "SOL")}
    assert (t[j] + 60 <= d["T"]).all()
    b = lc["BTC"]
    out, col = {}, {}
    for w in (15, 60):  # where the price stands inside its last 15 and 60 one-minute closes (internal bar strength)
        s = np.stack([b[i - w + 1: i + 1] for i in j])
        out[f"ibs{w}"] = 2 * (s[:, -1] - s.min(1)) / np.maximum(s.max(1) - s.min(1), 1e-9) - 1
    for w in (120, 240, 1440):  # distance from the high and the low of the last 2 hours, 4 hours and day, in units of usual movement
        s = np.stack([b[i - w: i] for i in j])
        sd = np.array([np.std(np.diff(b[i - 240: i + 1])) for i in j]) * np.sqrt(15) + 1e-9
        out[f"hi{w}"], out[f"lo{w}"] = np.clip((b[j] - s.max(1)) / sd, -8, 8), np.clip((b[j] - s.min(1)) / sd, -8, 8)
    for k in ("ETH", "SOL"):  # the gap between BTC and a coin that usually moves with it: hedge ratio and spread from the past 4 hours only
        r = np.empty(len(j))
        for n, i in enumerate(j):
            x, y = lc[k][i - 239: i + 1], b[i - 239: i + 1]
            h = np.cov(x, y)[0, 1] / max(x.var(), 1e-12)
            e = y - h * x
            r[n] = (e[-1] - e.mean()) / max(e.std(), 1e-9)
        out[f"gap_{k}"] = np.clip(r, -5, 5)
    col["place in the last 15 and 60 minutes"] = ["ibs15", "ibs60"]
    col["distance from recent highs and lows"] = [n for n in out if n[:2] in ("hi", "lo")]
    col["BTC against ETH and SOL (pairs)"] = ["gap_ETH", "gap_SOL"]
    return out, col


def gate(d: dict, p: np.ndarray, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """A learned skip / YES / NO choice (one-step reinforcement learning): the average paid result per state, learned on past windows,
    on a random 80% of them per seed. State: our chance less Kalshi's price (5 bins) by Kalshi's price (5 bins)."""
    g = np.random.default_rng(seed)
    ok = np.isfinite(p)
    edge = np.digitize(p - d["mid"], [-0.03, -0.01, 0.01, 0.03])
    st = edge * 5 + np.digitize(d["mid"], [0.2, 0.4, 0.6, 0.8])
    fy = d["y"] - d["ask"] - money.fee(d["ask"])
    cn = 1 - d["bid"]
    fn = (1 - d["y"]) - cn - money.fee(cn)
    net, done = np.zeros(len(p)), np.zeros(len(p), bool)
    for a, b in FOLDS[1:]:
        tr = np.flatnonzero(ok & (d["T"] < a - 86400))
        tr = tr[g.random(len(tr)) < 0.8]
        te = np.flatnonzero(ok & (d["T"] >= a) & (d["T"] < b))
        n = np.bincount(st[tr], minlength=25) + 20.0  # 20 imagined windows at zero keep thin states quiet
        qy, qn = np.bincount(st[tr], fy[tr], 25) / n, np.bincount(st[tr], fn[tr], 25) / n
        act = np.where((qy > 0) & (qy >= qn), 1, np.where(qn > 0, -1, 0))[st[te]]
        net[te] = np.where(act == 1, fy[te], np.where(act == -1, fn[te], 0))
        done[te] = act != 0
    return net, done


def main() -> None:
    d = data.load(10)
    y, T, R = d["y"], d["T"], dict(ideas=[], learning_curve=[], gate={})
    K = d["mid"]
    base = folds(d, ridge_with(d, np.zeros((len(y), 0)), [], 100.0))
    q = np.isfinite(base)

    def row(idea: str, source: str, exp: str, p: np.ndarray) -> None:
        c = stats.compare(K[q], p[q], y[q], T[q], draws=4000)
        e = stats.compare(base[q], p[q], y[q], T[q], draws=4000)
        R["ideas"].append(dict(idea=idea, source=source, experiment=exp, n=c["n"], accuracy=c["acc_new"], points=c["points"],
                               points_range=c["points_range"], brier=c["brier_new"], brier_diff=1e4 * c["brier_diff"],
                               brier_range=[1e4 * v for v in c["brier_range"]], over_base=1e4 * e["brier_diff"],
                               over_base_range=[1e4 * v for v in e["brier_range"]]))
        r = R["ideas"][-1]
        print(f"{idea:44s} acc {100 * r['accuracy']:.2f} ({r['points']:+.2f}) Brier x1e4 against Kalshi {r['brier_diff']:+.1f} "
              f"{np.round(r['brier_range'], 1)} on top of fair value {r['over_base']:+.1f} {np.round(r['over_base_range'], 1)}", flush=True)

    row("Kalshi price with fair value", "P16, V01", "E02", base)
    F, col = candle_inputs(d)
    src = {"place in the last 15 and 60 minutes": ("V09", "E09"), "distance from recent highs and lows": ("V08", "E09"),
           "BTC against ETH and SOL (pairs)": ("V01 22-31, P06, P07", "E20")}
    for k, n in col.items():
        row(k, *src[k], folds(d, ridge_with(d, np.stack([F[c] for c in n], 1), n)))

    def iso(tr: np.ndarray, te: np.ndarray) -> np.ndarray:
        return np.clip(IsotonicRegression(y_min=0.01, y_max=0.99, out_of_bounds="clip").fit(K[tr], y[tr]).predict(K[te]), 0.01, 0.99)
    row("Kalshi price, corrected by past hit rates", "P15, P20", "E03", folds(d, iso))
    w = np.load(DATA / "out/walk_10.npz")
    at = dict(zip(w["tick"], w["p"], strict=True))
    cand = np.array([at.get(t, np.nan) for t in d["tick"]])
    row("frozen recipe (blend-1)", "all", "E12", cand)

    for share in (0.125, 0.25, 0.5, 1.0):  # learning curve: only the most recent share of the past is used
        def f(tr: np.ndarray, te: np.ndarray, s: float = share) -> np.ndarray:
            k = tr[-int(len(tr) * s):]
            return models.predict(models.fit_candidate(d["X"][k], y[k], d["names"], 1), d["X"][te], d["names"])
        p = folds(d, f)
        c = stats.compare(K[q], p[q], y[q], T[q], draws=2000)
        R["learning_curve"].append(dict(share=share, windows=int(np.mean([share * np.sum(T < a - 86400) for a, _ in FOLDS])),
                                        brier_diff=1e4 * c["brier_diff"], brier_range=[1e4 * v for v in c["brier_range"]],
                                        accuracy=c["acc_new"]))
        print("learning curve", R["learning_curve"][-1], flush=True)

    k = T >= FOLDS[1][0]
    k &= T < FOLDS[-1][1]
    runs = []
    for s in range(10):
        net, done = gate(d, cand, s)
        runs.append([float(100 * net[k].mean()), int(done[k].sum())])
    fixed = money.trades(np.where(np.isfinite(cand), cand, K), d["bid"], d["ask"], y)
    R["gate"] = dict(windows=int(k.sum()), cents_per_window=[r[0] for r in runs], trades=[r[1] for r in runs],
                     fixed_rule_cents_per_window=float(100 * fixed["net"][k].mean()), fixed_rule_trades=int(fixed["ok"][k].sum()))
    net, _ = gate(d, cand, 0)
    R["gate"]["range_first_seed"] = stats.rng(100 * stats.Days(T[k], 4000).mean(net[k]))
    print("gate", R["gate"])
    (DATA / "extra.json").write_text(json.dumps(R, indent=1))


if __name__ == "__main__":
    main()
