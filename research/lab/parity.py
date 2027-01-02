"""Does the bot's own code give the tested forecast? Once on the prices it was tested on, once on Coinbase's, which the bot really sees.

    python -m research.lab.parity same        # Binance's seconds through the bot's code: must equal the tested inputs. Only rngpos differs: the bot has last prices, not each second's high and low
    python -m research.lab.parity coinbase    # Coinbase's seconds of the days in raw/cbday
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import UTC, datetime

import numpy as np

from src.strategy import value_hold as V

from . import data, live, money, stats
from .paths import DATA
from .walk import FOLDS

S0 = 1773532800
NEED = V.HOUR + 5


def tape() -> tuple[dict, dict]:
    with sqlite3.connect(DATA / "raw/k.db") as q:
        K = {(t, e): r for t, e, *r in q.execute("select ticker,end_ts,bc,ac,bh,al from k")}
        P = {c: 1 if r == "yes" else -1 for c, r in q.execute("select close_ts,result from m")}
    return K, P


def quotes(K: dict, tick: str, T: int) -> list[tuple[float, float, float]]:
    """Four ends of minutes, and the last minute's highest bid and lowest ask as one more quote in it."""
    o = [(T - 60 * k, *K[tick, T - 60 * k][:2]) for k in (3, 2, 1, 0) if (tick, T - 60 * k) in K]
    bh, al = K[tick, T][2:]
    return [x for x in [*o[:-1], (T - 30, bh, al), o[-1]] if x[1] is not None and x[2] is not None]


def rebuild(d: dict, k: np.ndarray, closes: object, K: dict, P: dict) -> list[dict | None]:
    out = []
    for i in k:
        T, c = int(d["T"][i]), closes(int(d["T"][i]), int(d["close"][i]) - 900)
        out.append(None if c is None else V.inputs(T, int(d["close"][i]) - 900, c, quotes(K, str(d["tick"][i]), T), P))
    return out


def same() -> None:
    C, (K, P) = np.load(DATA / "out/s_c.npy", mmap_mode="r"), tape()
    F = json.loads(live.FORECAST.read_text())["minutes_left"]
    for m in live.LOOKS:
        d = data.load(m)
        k = np.linspace(200, len(d["T"]) - 1, 1500).astype(int)
        R = rebuild(d, k, lambda T, _: np.asarray(C[T - NEED - S0 : T - S0], float), K, P)
        X = d["X"][k]
        worst = {n: float(np.abs(np.array([r[n] for r in R]) - X[:, d["names"].index(n)]).max()) for n in live.LIVE}
        p = np.array([V.chance_of_yes(F[str(m)], r) for r in R])
        q = np.array([V.chance_of_yes(F[str(m)], dict(zip(d["names"], x, strict=True))) for x in X])
        print(m, "minutes left, largest difference of a chance", f"{np.abs(p - q).max():.5f}", "| inputs that differ by more than 0.001:", {n: round(w, 3) for n, w in worst.items() if w > 1e-3})


def coinbase() -> None:
    K, P = tape()
    Z = {}
    for f in sorted((DATA / "raw/cbday").glob("*.npz")):
        z = np.load(f)
        assert z["trades"] == z["expected"], f
        last, s = z["last"], int(z["start"])
        i = np.maximum.accumulate(np.where(np.isfinite(last), np.arange(len(last)), 0))
        Z[s] = (last[i], np.arange(len(last)) - i)

    def closes(T: int, opened: int) -> np.ndarray | None:
        for s, (p, hole) in Z.items():
            a, b = T - NEED - s, T - s
            if a >= 60 and b <= len(p) and V.no_holes(hole[a:b], NEED - (T - opened)):
                return p[a:b]
        return None

    R = dict(days=len(Z))
    for m in live.LOOKS:
        d = data.load(m)
        n = d["names"]
        k = np.array([i for i, T in enumerate(d["T"]) if any(s + 4500 <= T < s + 90900 for s in Z)])
        I = rebuild(d, k, closes, K, P)
        k, I = k[[r is not None for r in I]], [r for r in I if r is not None]
        A, B = np.full(len(k), np.nan), np.full(len(k), np.nan)
        for a, b in FOLDS:
            tr, te = d["T"] < a - 86400, np.flatnonzero((d["T"][k] >= a) & (d["T"][k] < b))
            if len(te):
                M = live.fit(d["X"][tr], d["y"][tr], n, False)
                A[te] = [V.chance_of_yes(M, dict(zip(n, x, strict=True))) for x in d["X"][k[te]]]
                B[te] = [V.chance_of_yes(M, I[j]) for j in te]
        q = np.isfinite(A)  # days before May only teach
        k, A, B = k[q], A[q], B[q]
        y, t, bid, ask, mid = (d[c][k] for c in ("y", "T", "bid", "ask", "mid"))
        r = R[m] = dict(windows=len(k), left_out=int(sum(any(s + 4500 <= T < s + 90900 for s in Z) for T in d["T"])) - len(k), usual_gap=float(np.median(np.abs(A - B))), gap_95=float(np.percentile(np.abs(A - B), 95)), toward_the_cheap_side=float(np.mean((B - A) * np.where(d["mid"][k] < 0.5, 1, -1))),
                        right={c: round(100 * float(stats.correct(v, y).mean()), 2) for c, v in (("tested prices", A), ("Coinbase", B), ("Kalshi", mid))})
        w = stats.Days(t)
        for c, e in (("error Coinbase minus tested", stats.brier(B, y) - stats.brier(A, y)), ("error Coinbase minus Kalshi", stats.brier(B, y) - stats.brier(mid, y))):
            r[c] = [round(1e4 * float(e.mean()), 2), *(round(1e4 * x, 2) for x in stats.rng(w.mean(e)))]
        ta, tb = (money.trades(v, bid, ask, y, margin=0.02, cap=0.5) for v in (A, B))
        r["buys"] = {"tested prices": int(ta["ok"].sum()), "Coinbase": int(tb["ok"].sum()), "the same": int((ta["ok"] & tb["ok"] & (ta["side"] == tb["side"])).sum())}
        r["cents a buy"] = {c: round(100 * float(x["net"][x["ok"]].mean()), 2) for c, x in (("tested prices", ta), ("Coinbase", tb)) if x["ok"].any()}
        old = [str(datetime.fromtimestamp(s + 4500, UTC).date()) for s in Z]
        r["of the days"] = [old[0], old[-1]]
        print(m, json.dumps(r, indent=1), flush=True)
    (DATA / "out/parity.json").write_text(json.dumps(R, indent=1))


if __name__ == "__main__":
    {"same": same, "coinbase": coinbase}[sys.argv[1]]()
