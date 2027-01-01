"""Strategy two's forecast taught on Coinbase's own seconds, through the bot's own code, instead of on Binance's.

    python -m research.lab.taught build      # inputs of every older window whose day is in raw/cbday
    python -m research.lab.taught test       # May to August, month by month: taught on Coinbase against taught on Binance, both fed with Coinbase; writes results_data/taught_coinbase.json
    python -m research.lab.taught export     # the bot's file, learned on all of them

Decided before the first look (Dec 31 2026, 11:40 AM Central): the Coinbase-taught one goes into the bot when its error on Coinbase's
prices is the lower one with 10 and 7 minutes left taken together. Money is shown afterwards and decides nothing.
"""

from __future__ import annotations

import json
import sys

import numpy as np

from src.strategy import value_hold as V

from . import data, live, models, money, stats
from .paths import DATA, RESULTS
from .parity import NEED, quotes, tape
from .walk import FOLDS


def build() -> None:
    K, P = tape()
    D = {m: data.load(m) for m in live.LOOKS}
    keep = {m: ([], []) for m in live.LOOKS}
    for f in sorted((DATA / "raw/cbday").glob("*.npz")):
        z = np.load(f)
        if z["trades"] != z["expected"]:
            raise SystemExit(f"trades missing in {f}")
        last, s = z["last"], int(z["start"])
        i = np.maximum.accumulate(np.where(np.isfinite(last), np.arange(len(last)), 0))
        price, hole = last[i], np.arange(len(last)) - i
        for m, d in D.items():
            for k in np.flatnonzero((d["T"] >= s + 4500) & (d["T"] < s + 90900)):
                T = int(d["T"][k])
                a, b = T - NEED - s, T - s
                if not V.no_holes(hole[a:b], NEED - (T - int(d["close"][k]) + 900)):
                    continue
                x = V.inputs(T, int(d["close"][k]) - 900, price[a:b], quotes(K, str(d["tick"][k]), T), P)
                keep[m][0].append(k)
                keep[m][1].append([x[n] for n in live.LIVE])
    for m, (k, X) in keep.items():
        np.savez_compressed(DATA / f"out/taught_{m}.npz", k=np.array(k), X=np.array(X))
        print(m, "minutes left:", len(k), "of", len(D[m]["T"]), "older windows")


def load(m: int) -> tuple[dict, np.ndarray, np.ndarray]:
    z = np.load(DATA / f"out/taught_{m}.npz")
    o = np.argsort(z["k"])
    return data.load(m), z["k"][o], z["X"][o]


def test() -> None:
    R, both = {}, []
    for m in live.LOOKS:
        d, k, C = load(m)
        B, n = d["X"][:, [d["names"].index(c) for c in live.LIVE]], live.LIVE
        y, T = d["y"][k], d["T"][k]
        own, other = np.full(len(k), np.nan), np.full(len(k), np.nan)
        for a, b in FOLDS:
            te = (T >= a) & (T < b)
            if te.any():
                tr, tb = T < a - 86400, d["T"] < a - 86400
                own[te] = models.predict(live.fit(C[tr], y[tr], n, False), C[te], n)
                other[te] = models.predict(live.fit(B[tb], d["y"][tb], n, False), C[te], n)
        q = np.isfinite(own)
        y, T, own, other, mid, bid, ask = y[q], T[q], own[q], other[q], *(d[c][k][q] for c in ("mid", "bid", "ask"))
        np.savez_compressed(DATA / f"out/taught_walk_{m}.npz", tick=d["tick"][k][q], T=T, y=y, V1=own, binance=other, mid=mid, bid=bid, ask=ask)
        w = stats.Days(T)
        r = R[m] = dict(windows=len(y), days=len(w.u), right={c: round(100 * float(stats.correct(v, y).mean()), 2) for c, v in (("Coinbase-taught", own), ("Binance-taught", other), ("Kalshi", mid))})
        for c, u, v in (("Coinbase-taught minus Binance-taught", own, other), ("Coinbase-taught minus Kalshi", own, mid), ("Binance-taught minus Kalshi", other, mid)):
            e = stats.brier(u, y) - stats.brier(v, y)
            r["error " + c] = [round(1e4 * float(e.mean()), 2), *(round(1e4 * x, 2) for x in stats.rng(w.mean(e)))]
            if v is other:
                both.append(e)
        print(m, json.dumps(r, indent=1))
    R["both together"] = 1e4 * float(np.concatenate(both).mean())
    R["goes into the bot"] = "Coinbase-taught" if R["both together"] < 0 else "Binance-taught"
    print("together", round(R["both together"], 2), "|", R["goes into the bot"])
    for m in live.LOOKS:
        z = np.load(DATA / f"out/taught_walk_{m}.npz")
        for c in ("V1", "binance"):
            for name, cap in (("50 cents or less", 0.50), ("any price", None)):
                s = money.summary(money.trades(z[c], z["bid"], z["ask"], z["y"], margin=0.02, cap=cap), z["T"])
                R[m][f"money {c}, {name}"] = {x: s.get(x) for x in ("trades", "won", "needed", "cents_per_trade", "cents_per_trade_range")}
                print(m, c, name, s.get("trades"), round(s.get("cents_per_trade", 0), 2), np.round(s.get("cents_per_trade_range", [0, 0]), 2))
    from .r10_market import buys, held, score  # the main rule since Dec 31, 3:29 PM: Kalshi's favorite at 80 cents or less, 10 then 7 minutes left

    for c in ("V1", "binance"):

        def seen(m: int, c: str = c) -> dict:
            z = np.load(DATA / f"out/taught_walk_{m}.npz")
            return {k: z[k] for k in ("tick", "T", "bid", "ask", "y")} | dict(p=z[c], close=z["T"] + 60 * m)

        r = buys(seen, True, 0.80)
        s = R[f"favorite {c}"] = score(held(r), r)
        print(c, "favorite at 80 cents or less:", s["buys"], round(s["cents"], 2), np.round(s["range"], 2))
    (RESULTS / "taught_coinbase.json").write_text(json.dumps(R, indent=1) + "\n")


def export() -> None:
    M = {}
    for m in live.LOOKS:
        d, k, C = load(m)
        M[m] = live.fit(C, d["y"][k], live.LIVE, False)
    live.write("live-1, taught on Coinbase", M)


if __name__ == "__main__":
    {"build": build, "test": test, "export": export}[sys.argv[1]]()
