"""What each of the old bot's 18 signals is worth. A signal is taken out (set to zero, so it does not count in the agreement vote either)
and the forecast is built again: raw, smoothing over 26 cycles, pull to Kalshi's price. python -m research.lab.ablation"""

from __future__ import annotations

import json
import sys

import numpy as np
from numba import njit

from . import data, stats
from . import incumbent as inc
from .paths import DATA, SPLIT

MAY = 1777593600  # May 1 2026 UTC: the building period of every other table


@njit(cache=True)
def rebuild(hist: np.ndarray, mid: np.ndarray, w: np.ndarray, keep: np.ndarray) -> np.ndarray:
    out = np.empty((len(mid), 2))
    for i in range(len(mid)):
        prev = np.nan
        for k in range(hist.shape[1]):
            prev = inc.smooth(inc.raw_probability(hist[i, k, :18] * keep, hist[i, k, 18], w), prev)
        out[i, 0], out[i, 1] = inc.anchor(prev, mid[i]), prev
    return out


def table(z: dict, y: np.ndarray, draws: int = 4000) -> dict:
    h, mid, T = z["hist"].astype(float), z["mid"], z["T"]
    full = rebuild(h, mid, inc.W, np.ones(18))
    assert np.abs(full[:, 0] - z["p"]).max() < 1e-4, "the rebuilt forecast is not the replayed one"
    D = stats.Days(T, draws)
    p, own = full[:, 0], full[:, 1]
    last = h[:, -1, :18]
    a, b = stats.correct(p, y), stats.brier(p, y)
    R = dict(n=len(y), accuracy=float(a.mean()), brier=float(b.mean()), kalshi_accuracy=float(stats.correct(mid, y).mean()),
             kalshi_brier=float(stats.brier(mid, y).mean()), says_half=float(np.mean(np.round(p, 4) == 0.5)),
             has_opinion=float(np.mean(np.abs(own - 0.5) >= 0.03)), signals=[])
    o = np.abs(own - 0.5) >= 0.03
    R["opinion_right"] = float(stats.correct(own[o], y[o]).mean())
    R["opinion_right_kalshi_there"] = float(stats.correct(mid[o], y[o]).mean())
    R["opinion_range"] = stats.rng(100 * stats.Days(T[o], draws).mean(stats.correct(own[o], y[o])))
    for k, n in enumerate(inc.SIG):
        s = last[:, k]
        act = np.abs(s) > 0.05
        r = dict(signal=n, weight=float(inc.W[k]), active=float(act.mean()))
        if act.sum() >= 30:
            c = ((s[act] > 0) == (y[act] == 1)).astype(float)
            r |= dict(n_active=int(act.sum()), right_when_active=float(c.mean()),
                      right_range=stats.rng(100 * stats.Days(T[act], draws).mean(c)))
        if act.any() and inc.W[k] > 0 or n == "settlement_bias":
            keep = np.ones(18)
            keep[k] = 0
            q = rebuild(h, mid, inc.W, keep)[:, 0]
            da, db = stats.correct(q, y) - a, stats.brier(q, y) - b
            r |= dict(without_points=float(100 * da.mean()), without_points_range=stats.rng(100 * D.mean(da)),
                      without_brier=float(1e4 * db.mean()), without_brier_range=stats.rng(1e4 * D.mean(db)), changed_side=float(np.mean(da != 0)))
        R["signals"].append(r)
    zero = np.zeros(18)
    q = rebuild(h, mid, inc.W, zero)[:, 0]
    R["without_all_signals_accuracy"] = float(stats.correct(q, y).mean())
    R["opposite_of_own_opinion"] = float(1 - R["opinion_right"])
    return R


def main(part: str = "older") -> dict:
    z = np.load(DATA / "out/old10.npz")
    r = data.results()
    close = z["T"] + 600
    k = (close <= SPLIT) & (z["T"] >= MAY) if part == "older" else close > SPLIT
    if part != "older" and not (data.DATA / "out/unseen_paired.npz").exists():
        raise SystemExit("the unseen windows are not open yet")
    d = {n: z[n][k] for n in ("hist", "mid", "T", "p", "tick")}
    R = table(d, np.array([r[t] == "yes" for t in d["tick"]], float))
    (DATA / f"ablation_{part}.json").write_text(json.dumps(R, indent=1))
    return R


if __name__ == "__main__":
    R = main(sys.argv[1] if len(sys.argv) > 1 else "older")
    print({k: v for k, v in R.items() if k != "signals"})
    for s in R["signals"]:
        print(s)
