"""Round two, R10: strategy two split into buys with the market and against it (rules in research/round_two_protocol.md).

    python -m research.lab.r10_market      # writes results_data/r10_market.json, and the buys to LAB_DATA/out/r2/R10.npz
    python -m research.lab.r10_market even # R11: the same buys right up to break-even, writes results_data/r11_break_even.json
    python -m research.lab.r10_market late # after the test: how much of the result hangs on buying at once, writes results_data/r10_late.json
"""

from __future__ import annotations

import json
import sqlite3
import sys

import numpy as np

from . import live, models, money, stats
from .paths import DATA, RESULTS

EARLY = DATA / "r2/r5"  # quotes and inputs of Dec 10 2025 to Mar 18 2026, made by r2_r5
FROM_HERE = 1773878400  # round one's first window; the early ones close before it
THEN = RESULTS / "live1_binance_forecast.json"  # the forecast of Dec 31 2026, noon, taught on Binance's prices: what R10 to R12 were run with
MARGIN, OFFER, OUT = 0.02, 0.10, 120  # room, the scalp's step, seconds left when it gives up


def early(mark: int, forecast: object = THEN) -> dict:
    """The early windows with a forecast that never learned from them."""
    z = np.load(EARLY / f"out/feat_{mark}.npz")
    keep = z["close"] < FROM_HERE
    names = [str(n) for n in z["names"]]
    d = {k: z[k][keep] for k in ("tick", "T", "close", "bid", "ask")}
    parts = json.loads(forecast.read_text())["minutes_left"][str(mark)]["parts"]
    m = dict(name="live-1", names=names, parts=[dict(kind="ridge") | {k: np.array(v) if k in ("mean", "scale", "coef") else v for k, v in p.items()} for p in parts])
    d["p"] = models.predict(m, z["X"][keep].astype(float), names)
    with sqlite3.connect(EARLY / "raw/k.db") as q:
        r = dict(q.execute("select ticker,result from m"))
    d["y"] = np.array([r[t] == "yes" for t in d["tick"]], float)
    return d


def later(mark: int) -> dict:
    """May to August, each month forecast by a model that learned only from what came before."""
    z = np.load(DATA / f"out/live_{mark}.npz")
    return {k: z[k] for k in ("tick", "T", "close", "bid", "ask", "y")} | dict(p=z["V1"])


def look(d: dict, with_market: bool, cap: float, room: float = MARGIN) -> dict:
    """Which windows are bought at this look, on which side, for how much."""
    side = np.where(np.round(d["bid"] + d["ask"] - 1, 6) > 0, 1, -1) * (1 if with_market else -1)
    pay = np.round(np.where(side == 1, d["ask"], 1 - d["bid"]), 4)
    chance = np.where(side == 1, d["p"], 1 - d["p"])
    level = np.round(d["bid"] + d["ask"] - 1, 6) == 0  # no favorite: no buy
    ok = ~level & (pay >= 0.01) & (pay <= cap) & (chance - pay - money.fee(pay) > room)
    return dict(ok=ok, side=side, pay=pay, win=np.where(side == 1, d["y"] == 1, d["y"] == 0), gap=d["ask"] - d["bid"])


def buys(get, with_market: bool, cap: float, room: float = MARGIN) -> dict:  # noqa: ANN001
    a, b = get(10), get(7)
    x, w = look(a, with_market, cap, room), look(b, with_market, cap, room)
    at = {t: i for i, t in enumerate(b["tick"])}
    j = np.array([at.get(t, -1) for t in a["tick"]])
    late = ~x["ok"] & (j >= 0) & w["ok"][j]
    r = {k: np.where(late, w[k][j], x[k]) for k in ("side", "pay", "win", "gap")}
    return r | dict(ok=x["ok"] | late, late=late, tick=a["tick"], close=a["close"], T=np.where(late, b["T"][j], a["T"]))


def held(r: dict, pay: np.ndarray | None = None) -> np.ndarray:
    pay = r["pay"] if pay is None else pay
    return np.where(r["ok"], r["win"] - pay - money.fee(pay), 0.0)


def minutes(db) -> dict:  # noqa: ANN001
    """ticker -> {second: (bid, ask, highest bid, lowest ask) of the minute that ended then}"""
    out: dict = {}
    with sqlite3.connect(db) as q:
        for t, s, bc, ac, bh, al in q.execute("select ticker,end_ts,bc,ac,bh,al from k"):
            out.setdefault(t, {})[s] = (bc, ac, bh, al)
    return out


def scalp(r: dict, K: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """B1 (out with 2 minutes left), B2 (held if not taken), and which offers were taken."""
    b1, b2, taken = np.zeros(len(r["ok"])), held(r), np.zeros(len(r["ok"]), bool)
    for i in np.nonzero(r["ok"])[0]:
        k, yes, pay = K[str(r["tick"][i])], r["side"][i] == 1, r["pay"][i]
        cost, goal, stop = pay + money.fee(pay), pay + OFFER, int(r["close"][i]) - OUT
        best = lambda v: (v[2] if yes else 1 - v[3]) if None not in v else -1  # the best buyer of our side in that minute  # noqa: E731
        now = [k[s] for s in range(int(r["T"][i]) + 60, stop + 1, 60) if s in k]
        after = [k[s] for s in range(stop + 60, int(r["close"][i]) + 1, 60) if s in k]
        if any(best(v) >= goal + 0.01 - 1e-9 for v in now):
            b1[i] = b2[i] = goal - cost
            taken[i] = True
            continue
        if any(best(v) >= goal + 0.01 - 1e-9 for v in after):
            b2[i] = goal - cost
        last = k.get(stop)
        out = None if last is None else last[0] if yes else None if last[1] is None else 1 - last[1]
        out = max(out or 0.0, 0.0)  # nobody buys: worth nothing
        b1[i] = out - money.fee(np.array(out)) - cost
    return b1, b2, taken


def score(net: np.ndarray, r: dict, pay: np.ndarray | None = None) -> dict:
    ok, w = r["ok"], stats.Days(r["close"] - 900)
    n = int(ok.sum())
    if not n:
        return dict(buys=0)
    pay = r["pay"] if pay is None else pay
    each = w.sums(np.where(ok, net, 0)) / np.maximum(w.sums(ok.astype(float)), 1)
    return dict(
        windows=len(ok), days=len(w.u), buys=n, won=100 * float(r["win"][ok].mean()), needed=100 * float((pay + money.fee(pay))[ok].mean()),
        cents=100 * float(net[ok].mean()), range=[100 * x for x in stats.rng(each)],
    )  # fmt: skip


def better(a: np.ndarray, b: np.ndarray, r: dict) -> list[float]:
    """Cents a buy that a makes more than b, on the same buys."""
    w, ok = stats.Days(r["close"] - 900), r["ok"]
    d = np.where(ok, a - b, 0)
    return [100 * float(d[ok].mean()), *(100 * x for x in stats.rng(w.sums(d) / np.maximum(w.sums(ok.astype(float)), 1)))]


def minute_later(r: dict, K: dict) -> dict:
    """The same buys at the ask one minute later; a side that costs 99 cents or more by then, or has no price, is not bought."""
    pay = np.full(len(r["ok"]), np.nan)
    for i in np.nonzero(r["ok"])[0]:
        v = K[str(r["tick"][i])].get(int(r["T"][i]) + 60)
        if v and None not in v[:2]:
            pay[i] = v[1] if r["side"][i] == 1 else 1 - v[0]
    ok = r["ok"] & np.isfinite(pay) & (pay >= 0.01) & (pay <= 0.99)
    pay = np.where(ok, pay, 0.5)
    s = r | dict(ok=ok, pay=pay)
    return score(held(s), s)


def months(net: np.ndarray, r: dict) -> dict:
    m = (r["close"] - 1).astype("datetime64[s]").astype("datetime64[M]").astype(str)
    return {k: [int((r["ok"] & (m == k)).sum()), 100 * float(net[r["ok"] & (m == k)].mean())] for k in np.unique(m) if (r["ok"] & (m == k)).any()}


def even() -> None:
    """R11: how far below break-even must the price be? The favorite at 80 cents or less. Judged on May to August."""
    R = {}
    for block, get in (("May to August", later), ("Dec 10 to Mar 18", early)):
        base = buys(get, True, 0.80)
        R[block] = {"room 2 cents": score(held(base), base)}
        for room, name in ((0.0, "room 0 cents"), (0.01, "room 1 cent"), (0.03, "room 3 cents")):
            b = buys(get, True, 0.80, room)
            R[block][name] = score(held(b), b)
            if room < MARGIN:
                more = b | dict(ok=b["ok"] & ~base["ok"])
                R[block][f"only the extra buys, {name}"] = score(held(more), more)
    (RESULTS / "r11_break_even.json").write_text(json.dumps(R, indent=1) + "\n")
    print(json.dumps(R, indent=1))


def taught(mark: int) -> dict:
    """May to August on Coinbase's prices, with the forecast taught on them, each month from the past only."""
    z = np.load(DATA / f"out/taught_walk_{mark}.npz")
    return {k: z[k] for k in ("tick", "T", "bid", "ask", "y")} | dict(p=z["V1"], close=z["T"] + 60 * mark)


def late() -> None:
    """Was Kalshi's price late? How much of the forecast's difference from its middle price is gone one minute later, and the rule's buys at once and a
    minute later. Asked for on Dec 31 2026, 7:12 PM Central, after R10: it explains that result and judges nothing. The last block is a second look at
    the used-up winter windows with the forecast taught on Coinbase, fed with Binance's prices, because Coinbase's seconds of that winter were not loaded."""
    R = {}
    for block, get, db in (
        ("Dec 10 to Mar 18", early, EARLY / "raw/k.db"), ("May to August", later, DATA / "raw/k.db"), ("May to August, taught on Coinbase", taught, DATA / "raw/k.db"),
        ("Dec 10 to Mar 18, taught on Coinbase, a second look", lambda m: early(m, live.FORECAST), EARLY / "raw/k.db"),
    ):  # fmt: skip
        K = minutes(db)
        R[block] = {}
        for m in (10, 7):
            d = get(m)
            mid = (d["bid"] + d["ask"]) / 2
            q = [K.get(str(t), {}).get(int(s) + 60, (None, None))[:2] for t, s in zip(d["tick"], d["T"], strict=True)]
            after = np.array([np.nan if None in v else sum(v) / 2 for v in q])
            ok = np.isfinite(after) & np.isfinite(mid)
            g, move = (d["p"] - mid)[ok], (after - mid)[ok]
            R[block][f"closed in a minute, {m} left"] = 100 * float((g * move).sum() / (g * g).sum())
        r = buys(get, True, 0.80)
        now, then = score(held(r), r), minute_later(r, K)
        R[block] |= {"at once": now, "a minute later": then}
    (RESULTS / "r10_late.json").write_text(json.dumps(R, indent=1) + "\n")
    for k, v in R.items():
        print(k, {a: (round(b, 1) if isinstance(b, float) else (b["buys"], round(b["cents"], 2), np.round(b["range"], 1).tolist())) for a, b in v.items()})


def main() -> None:
    R, Z = {}, {}
    for block, get, db in (("Dec 10 to Mar 18", early, EARLY / "raw/k.db"), ("May to August", later, DATA / "raw/k.db")):
        K = minutes(db)
        a, b = buys(get, True, 0.80), buys(get, False, 0.50)
        n, m = held(a), held(b)
        b1, b2, taken = scalp(b, K)
        tight = a | dict(ok=a["ok"] & (a["gap"] <= 0.02 + 1e-9))
        R[block] = {
            "A with the market, held": score(n, a) | dict(from_second_look=int(a["late"].sum()), months=months(n, a)),
            "A, paid a minute later": minute_later(a, K),
            "A, gap at most 2 cents": score(held(tight), tight),
            "B0 against it, held": score(m, b) | dict(months=months(m, b)),
            "B1 against it, scalp, out with 2 minutes left": score(b1, b) | dict(offers_taken=int(taken.sum()), more_than_held=better(b1, m, b)),
            "B2 against it, scalp or held": score(b2, b) | dict(more_than_held=better(b2, m, b)),
        }
        k = block.split()[0]
        Z |= {f"{k}_{s}_{c}": v[c] for s, v in (("A", a), ("B", b)) for c in ("tick", "T", "close", "ok", "side", "pay", "win", "gap")}
        Z |= {f"{k}_A_net": n, f"{k}_B0": m, f"{k}_B1": b1, f"{k}_B2": b2}
    np.savez_compressed(DATA / "out/r2/R10.npz", **Z)
    for f in (DATA / "out/r2/R10.json", RESULTS / "r10_market.json"):
        f.write_text(json.dumps(R, indent=1) + "\n")
    print(json.dumps(R, indent=1))


if __name__ == "__main__":
    {"even": even, "late": late}.get(" ".join(sys.argv[1:]), main)()
