"""Round two, R9: the old strategies' votes as a filter for strategy two (rules in research/round_two_protocol.md, "R8 and R9").

    python -m research.lab.r9_filter      # writes results_data/r9_filter.json
    python -m research.lab.r9_filter winter   # R9b: the candle votes on the winter buys of R10, writes results_data/r9b_winter.json

Three votes, one from each source: the sum of the lab's chart strategies, of the candle setups on four charts, of the books' setups.
They are taken 10 minutes before the close. A buy made at the second look, with 7 minutes left, gets the same vote: it was known by then.
Two versions each: skip a buy when the vote points the other way, and buy only when it points the same way.
"""

from __future__ import annotations

import json
import sys

import numpy as np

from . import data, stats
from .paths import DATA, PRIMARY, RESULTS
from .r10_market import held, later, look, score

WAYS = ("skip when against", "only when it agrees")


def votes() -> dict[str, np.ndarray]:
    a, b, c = (np.load(DATA / f"r2/r8{k}/votes.npz") for k in "abc")
    tick = data.load(PRIMARY)["tick"]
    assert all((z["tick"] == tick).all() for z in (a, b, c))
    return {
        "chart strategies": a["V"].sum(1, dtype=int),
        "candle setups": b["sums"][:, -1].astype(int),
        "book setups": c["F"][:, -1].astype(int),
    }, tick


def any_side(cap: float) -> dict:
    """Strategy two as built: the side worth 2 cents more than it costs, whichever it is. At each look the better one."""
    from .r10_market import MARGIN
    from . import money

    out = {}
    for mark in (10, 7):
        d = later(mark)
        x = [look(d, w, cap) for w in (True, False)]
        # exactly 50/50 has no favorite; the rule as built still looks at both sides there
        level = np.round(d["bid"] + d["ask"] - 1, 6) == 0
        for r, s in zip(x, (1, -1), strict=True):
            pay, chance = np.round(np.where(s == 1, d["ask"], 1 - d["bid"]), 4), np.where(s == 1, d["p"], 1 - d["p"])
            ok = level & (pay >= 0.01) & (pay <= cap + 1e-9) & (chance - pay - money.fee(pay) > MARGIN)
            r["side"] = np.where(level, s, r["side"])
            r["pay"], r["ok"] = np.where(level, pay, r["pay"]), r["ok"] | ok
            r["win"] = np.where(r["side"] == 1, d["y"] == 1, d["y"] == 0)
            r["room"] = np.where(r["side"] == 1, d["p"], 1 - d["p"]) - r["pay"] - money.fee(r["pay"])
        first = x[0]["ok"] & (~x[1]["ok"] | (x[0]["room"] >= x[1]["room"]))
        out[mark] = {k: np.where(first, x[0][k], x[1][k]) for k in ("side", "pay", "win", "gap")} | dict(ok=x[0]["ok"] | x[1]["ok"], d=d)
    a, b = out[10], out[7]
    at = {t: i for i, t in enumerate(b["d"]["tick"])}
    j = np.array([at.get(t, -1) for t in a["d"]["tick"]])
    late = ~a["ok"] & (j >= 0) & b["ok"][j]
    r = {k: np.where(late, b[k][j], a[k]) for k in ("side", "pay", "win", "gap")}
    return r | dict(ok=a["ok"] | late, late=late, tick=a["d"]["tick"], close=a["d"]["close"])


def compare(r: dict, keep: np.ndarray, base: np.ndarray) -> dict:
    """Kept buys against skipped ones, in cents a contract."""
    net, w = held(r), stats.Days(r["close"] - 900)
    k, s = r["ok"] & keep, r["ok"] & ~keep
    a, b = score(net, r | dict(ok=k)), score(net, r | dict(ok=s))
    if not (k.any() and s.any()):
        return dict(kept=a, skipped=b)
    each = w.sums(np.where(k, net, 0)) / np.maximum(w.sums(k.astype(float)), 1) - w.sums(np.where(s, net, 0)) / np.maximum(w.sums(s.astype(float)), 1)
    return dict(kept=a, skipped=b, difference=a["cents"] - b["cents"], range=[100 * x for x in stats.rng(each)])


def main() -> None:
    V, tick = votes()
    at = {t: i for i, t in enumerate(tick)}
    out: dict = {}
    from .r10_market import buys

    for name, r, counts in (
        ("50 cents or less", any_side(0.50), True),
        ("any price", any_side(0.99), True),
        ("Kalshi's favorite at 80 cents or less", buys(later, True, 0.80), False),
    ):
        i = np.array([at[t] for t in r["tick"]])
        rows = {}
        for v, x in V.items():
            lean = np.sign(x[i]) * r["side"]
            for way, keep in zip(WAYS, (lean >= 0, lean > 0), strict=True):
                rows[f"{v}, {way}"] = compare(r, keep, r["ok"])
        out[name] = dict(judged=counts, all=score(held(r), r), filters=rows)
        print(f"{name}: {out[name]['all']['buys']} buys, {out[name]['all']['cents']:+.2f} c")
        for k, c in rows.items():
            if "range" in c:
                print(f"  {k:42s} kept {c['kept']['buys']:4d} {c['kept']['cents']:+6.2f}  skipped {c['skipped']['buys']:4d} {c['skipped']['cents']:+6.2f}  difference {c['difference']:+6.2f} [{c['range'][0]:+.2f}, {c['range'][1]:+.2f}]")
    (RESULTS / "r9_filter.json").write_text(json.dumps(out, indent=1) + "\n")


def winter() -> None:
    """R9b. The same votes at the same second, 10 minutes before the close, on the windows of Dec 10 2025 to Mar 18 2026."""
    from . import r8_candles as c
    from .r2_r4 import unix
    from .r10_market import buys, early

    r = buys(early, True, 0.80)
    c.START = unix(2025, 12, 1)  # history from here on; the first window is of Dec 10
    p, gap = c.prices()
    d, V = c.saved()
    assert (c.votes(p, d["T"].astype(int)) == V).all()  # an earlier start changes none of the votes used in R8 and R9
    T = r["close"].astype(int) - 60 * PRIMARY
    assert (T % 900 == 300).all() and T.min() - c.START > 86400
    sums = c.sums(c.votes(p, T))[:, -1]
    print("minutes missing", int(gap[: (T.max() - c.START) // 60].sum()))
    lean = np.sign(sums) * r["side"]
    out = dict(all=score(held(r), r), **{way: compare(r, keep, r["ok"]) for way, keep in zip(WAYS, (lean >= 0, lean > 0), strict=True)})
    ok = r["ok"]
    out["votes"] = {k: int((ok & q).sum()) for k, q in (("against", lean < 0), ("nothing", lean == 0), ("agree", lean > 0))}
    print(json.dumps(out, indent=1))
    (RESULTS / "r9b_winter.json").write_text(json.dumps(out, indent=1) + "\n")


if __name__ == "__main__":
    winter() if sys.argv[1:] == ["winter"] else main()
