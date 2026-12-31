"""How close is the replayed old bot to the forecasts the running bot saved (Dec 17 to 28)? Rebuilds each saved 10-minute forecast from
Coinbase trades, with the same inputs the unseen-window replay has. python -m research.lab.fidelity"""

from __future__ import annotations

import gzip
import json
from datetime import datetime

import numpy as np

from . import incumbent as inc
from . import stats
from .paths import DATA, RESULTS
from .replay import CYC, STEP

KEYS = ["flow_signal", "cross_exchange_signal", "taker_signal", "settlement_signal", "cross_asset_signal", "chainlink_signal", None, "funding_signal",
        "predicted_funding_signal", "liquidation_signal", "funding_divergence_signal", "liquidation_ratio_signal"]
HAVE = (3, 4, 7)  # last results, Ethereum market, funding: the outside inputs that can be rebuilt for old windows


def rebuild(z: dict, T: float, left: float, hour: int, ex: np.ndarray, mid: float) -> float:
    t, p, v = z["t"], z["p"], z["q"].astype(float)
    prev = float("nan")
    for j in range(CYC - 1, -1, -1):
        u = T - STEP * j
        n = np.searchsorted(t, u, "right")
        f = inc.tick_features(p, v, np.searchsorted(t, u - 1800), np.searchsorted(t, u - 900), np.searchsorted(t, u - 60), n)
        s, c = inc.signals(f, (T + left - u) / 900, hour, ex, inc.W)
        prev = inc.smooth(inc.raw_probability(s, c, inc.W), prev)
    return inc.anchor(prev, mid)


def main() -> None:
    R = [r for r in map(json.loads, gzip.open(DATA / "ex/bot_checkpoints.jsonl.gz", "rt")) if r["cp"] == 10 and r["left"] <= 620]
    O = []
    for r in R:
        g = DATA / f"raw/cblog/{r['ticker']}.npz"
        if not g.exists():
            continue
        F, z = json.loads(r["feat"]), dict(np.load(g))
        ex = np.array([float(F[k]) if k and i in HAVE else 0.0 for i, k in enumerate(KEYS)])
        full = np.array([float(F[k]) if k else 0.0 for k in KEYS])
        T, h = datetime.fromisoformat(r["ts"]).timestamp(), int(r["ts"][11:13])
        n = np.searchsorted(z["t"], T, "right")
        O.append((r["p"], rebuild(z, T, r["left"], h, ex, r["implied"]), rebuild(z, T, r["left"], h, full, r["implied"]), r["implied"], r["result"] == "yes", T - z["t"][max(0, n - 3600)]))
    a = np.array(O, float)
    p, q, w, m, y, back = a.T
    same = stats.side(p) == stats.side(q)
    out = dict(windows=len(a), same_side=float(same.mean()), same_side_all_inputs=float((stats.side(p) == stats.side(w)).mean()), median_gap=float(np.median(np.abs(p - q))), mean_gap=float(np.mean(np.abs(p - q))),
               correlation=float(np.corrcoef(p, q)[0, 1]), accuracy_saved=float(stats.correct(p, y).mean()), accuracy_replayed=float(stats.correct(q, y).mean()), accuracy_kalshi=float(stats.correct(m, y).mean()),
               brier_saved=float(stats.brier(p, y).mean()), brier_replayed=float(stats.brier(q, y).mean()), brier_kalshi=float(stats.brier(m, y).mean()),
               says_half_saved=float(np.mean(np.round(p, 4) == 0.5)), says_half_replayed=float(np.mean(np.round(q, 4) == 0.5)), look_back_minutes=[float(v) / 60 for v in np.percentile(back, [5, 25, 50, 75, 95])])
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "replay_fidelity.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
