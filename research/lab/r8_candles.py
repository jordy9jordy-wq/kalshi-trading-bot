"""Round two, idea R8b: the 40 candle setups as votes on the forecast (rules in research/round_two_protocol.md).

    python -m research.lab.r8_candles votes   # what every setup says at the decision second, for every older window
    python -m research.lab.r8_candles check   # proof that no candle that closes after the decision changes a vote
    python -m research.lab.r8_candles table   # each setup on each chart against Kalshi's price, May to August
    python -m research.lab.r8_candles test    # the one version, scored by round2.evaluate

The setups are the ones of the candle count of Dec 30 2026, one fixed definition each, copied without a change. The side is the one the books
give; four of the 40 have no side (last candle green, last candle red, inside bar, smallest of seven) and do not vote, so 36 are left.
Charts of 1, 3, 5 and 15 minutes start at the window's open. Ten minutes before the close the last finished candles are: the 5th minute, minutes
1 to 3, minutes 1 to 5, and the 15 minutes before the window. A setup speaks when that last candle completes it.
One version: up votes minus down votes for each chart, and all four charts together.
"""

from __future__ import annotations

import json
import sys

import numpy as np
from scipy.stats import false_discovery_control
from scipy.stats import t as student

from . import data, stats
from .paths import DATA, PRIMARY
from .r2_r4 import START as FIRST
from .r2_r4 import unix
from .walk import FOLDS

DIR = DATA / "r2/r8b"
START = unix(2026, 1, 1)  # history from here on; the first window is of Mar 18
CHARTS = (1, 3, 5, 15)
SUMS = [*(f"votes_{m}m" for m in CHARTS), "votes_all"]
FEWEST = 20  # a setup seen in fewer windows is shown and gets no p-value (it counts as 1), as in the candle count
SIDE = dict(  # what the books say: 1 up, -1 down
    big_green=1, big_red=-1, full_green=1, full_red=-1, close_high=1, close_low=-1, doji_rise=-1, doji_fall=1, hammer=1, hanging=-1,
    shooting=-1, inv_hammer=1, engulf_up=1, engulf_dn=-1, harami_up=1, harami_dn=-1, piercing=1, dark_cloud=-1, tweezer_bot=1, tweezer_top=-1,
    outside_up=1, outside_dn=-1, morning_star=1, evening_star=-1, soldiers=1, crows=-1, run3_up=1, run3_dn=-1, run5_up=1, run5_dn=-1,
    break_up=1, break_dn=-1, sweep_high=-1, sweep_low=1, fvg_up=1, fvg_dn=-1,
)  # fmt: skip
NAMES = [f"{k}_{m}m" for m in CHARTS for k in SIDE]


def lag(x: np.ndarray, k: int) -> np.ndarray:
    y = np.full(len(x), np.nan)
    y[k:] = x[:-k] if k else x
    return y


def before(x: np.ndarray, n: int, f: object) -> np.ndarray:
    """`f` over the n values before each one."""
    y = np.full(len(x), np.nan)
    if len(x) > n:
        y[n:] = f(np.lib.stride_tricks.sliding_window_view(x, n)[:-1], axis=1)
    return y


def flags(o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray) -> dict[str, np.ndarray]:  # noqa: E741
    """True on the candle that completes a setup. A is the average size of the 14 candles before; a fall or rise is one A in five candles."""
    with np.errstate(invalid="ignore", divide="ignore"):
        s = np.r_[0, np.cumsum(h - l)]
        A = np.full(len(h), np.nan)
        A[14:] = (s[14:-1] - s[:-15]) / 14
        A = np.where(A > 0, A, np.nan)
        r, b, up, dn = h - l, np.abs(c - o), c > o, c < o
        top, low = h - np.maximum(o, c), np.minimum(o, c) - l
        o1, h1, l1, c1, o2, h2, l2, c2 = (lag(x, k) for k in (1, 2) for x in (o, h, l, c))
        b1, b2 = np.abs(c1 - o1), np.abs(c2 - o2)
        move = {k: (lag(c, k) - lag(c, k + 5)) / A for k in (1, 2, 3)}
        fall, rise = {k: v <= -1 for k, v in move.items()}, {k: v >= 1 for k, v in move.items()}

        def row(x: np.ndarray, n: int) -> np.ndarray:
            return np.all([np.r_[np.zeros(k, bool), x[: len(x) - k]] for k in range(n)], axis=0)

        H, L = before(h, 10, np.max), before(l, 10, np.min)
        doji = (b <= 0.1 * r) & (r >= 0.5 * A)
        ham = (low >= 2 * b) & (top <= 0.25 * r) & (low >= 0.5 * r) & (r >= 0.5 * A)
        star = (top >= 2 * b) & (low <= 0.25 * r) & (top >= 0.5 * r) & (r >= 0.5 * A)
        within = (np.maximum(o, c) <= np.maximum(o1, c1)) & (np.minimum(o, c) >= np.minimum(o1, c1)) & (b <= 0.5 * b1) & (b1 >= 0.8 * A)
        F = dict(
            big_green=up & (b >= 0.6 * r) & (r >= 1.5 * A),
            big_red=dn & (b >= 0.6 * r) & (r >= 1.5 * A),
            full_green=up & (b >= 0.9 * r) & (r >= A),
            full_red=dn & (b >= 0.9 * r) & (r >= A),
            close_high=(h - c <= 0.1 * r) & (r >= A),
            close_low=(c - l <= 0.1 * r) & (r >= A),
            doji_rise=doji & rise[1],
            doji_fall=doji & fall[1],
            hammer=ham & fall[1],
            hanging=ham & rise[1],
            shooting=star & rise[1],
            inv_hammer=star & fall[1],
            engulf_up=up & (c1 < o1) & (o <= c1 + 0.05 * A) & (c >= o1) & (b > b1) & (b >= 0.5 * A) & fall[2],
            engulf_dn=dn & (c1 > o1) & (o >= c1 - 0.05 * A) & (c <= o1) & (b > b1) & (b >= 0.5 * A) & rise[2],
            harami_up=within & (c1 < o1) & fall[2],
            harami_dn=within & (c1 > o1) & rise[2],
            piercing=up & (c1 < o1) & (b1 >= 0.8 * A) & (c > (o1 + c1) / 2) & (c < o1) & fall[2],
            dark_cloud=dn & (c1 > o1) & (b1 >= 0.8 * A) & (c < (o1 + c1) / 2) & (c > o1) & rise[2],
            tweezer_bot=up & (c1 < o1) & (np.abs(l - l1) <= 0.05 * A) & fall[2],
            tweezer_top=dn & (c1 > o1) & (np.abs(h - h1) <= 0.05 * A) & rise[2],
            outside_up=(h > h1) & (l < l1) & up,
            outside_dn=(h > h1) & (l < l1) & dn,
            morning_star=up & (c2 < o2) & (b2 >= 0.8 * A) & (b1 <= 0.3 * A) & (c > (o2 + c2) / 2) & fall[3],
            evening_star=dn & (c2 > o2) & (b2 >= 0.8 * A) & (b1 <= 0.3 * A) & (c < (o2 + c2) / 2) & rise[3],
            soldiers=row(up & (b >= 0.5 * r) & (b >= 0.4 * A), 3) & (c > c1) & (c1 > c2),
            crows=row(dn & (b >= 0.5 * r) & (b >= 0.4 * A), 3) & (c < c1) & (c1 < c2),
            run3_up=row(up, 3),
            run3_dn=row(dn, 3),
            run5_up=row(up, 5),
            run5_dn=row(dn, 5),
            break_up=c > H,
            break_dn=c < L,
            sweep_high=(h > H) & (c < H),
            sweep_low=(l < L) & (c > L),
            fvg_up=l > h2,
            fvg_dn=h < l2,
        )
        known = np.isfinite(A) & np.isfinite(move[3])
        return {k: F[k] & known for k in SIDE}


def bars(p: np.ndarray, n: int) -> list[np.ndarray]:
    """Candles of n minutes from one-minute ones (rows: open, high, low, close). The first minute is the first of a window."""
    o, h, l, c = (x[: len(x) // n * n].reshape(-1, n) for x in p)  # noqa: E741
    return [o[:, 0], h.max(1), l.min(1), c[:, -1]]


def votes(p: np.ndarray, T: np.ndarray) -> np.ndarray:
    """1 up, -1 down, 0 nothing: one row per decision second, one column per setup and chart. Candle k of `p` closes at START + 60 (k + 1)."""
    out = []
    for n in CHARTS:
        last = (T - START) // (60 * n) - 1  # the last candle of this chart that has closed at T
        F = flags(*bars(p, n))
        out += [side * F[k][last].astype(np.int8) for k, side in SIDE.items()]
    return np.stack(out, 1).astype(np.int8)


def sums(V: np.ndarray) -> np.ndarray:
    s = V.reshape(len(V), len(CHARTS), len(SIDE)).sum(2)
    return np.column_stack([s, s.sum(1)])


def prices() -> tuple[np.ndarray, np.ndarray]:
    """One-minute candles from START to Aug 31 2026 and where one is missing (the last close is repeated there)."""
    z = np.load(DATA / "r2/r4/candles.npz")
    a = (START - FIRST) // 60
    return np.stack([z[f"spot_BTC.{k}"][a:] for k in "ohlc"]), z["spot_BTC.gap"][a:]


def saved() -> tuple[dict, np.ndarray]:
    d, z = data.load(PRIMARY), np.load(DIR / "votes.npz")
    assert (z["tick"] == d["tick"]).all() and list(z["names"]) == NAMES
    return d, z["V"]


def save_votes() -> None:
    d, (p, gap) = data.load(PRIMARY), prices()
    T = d["T"].astype(int)
    assert START % 900 == 0 and (T % 900 == 300).all() and (d["close"] - T == 600).all()
    V = votes(p, T)
    DIR.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(DIR / "votes.npz", tick=d["tick"], names=np.array(NAMES), V=V, sum_names=np.array(SUMS), sums=sums(V).astype(np.int8))
    print(V.shape, "windows and setups; minutes missing since", np.datetime64(START, "s"), int(gap.sum()), "of", len(gap))
    print("setups that speak in a window, on average", dict(zip(CHARTS, (V != 0).reshape(len(V), len(CHARTS), -1).sum(2).mean(0).round(2).tolist(), strict=True)))
    print("sum of votes: share up, none, down", {k: [round(float(np.mean(np.sign(s) == q)), 3) for q in (1, 0, -1)] for k, s in zip(SUMS, sums(V).T, strict=True)})


def check(draws: int = 300) -> None:
    """For random windows: replace every candle that closes after T by nonsense and take all votes again, of this window and of all before it."""
    d, V = saved()
    p, _ = prices()
    T = d["T"].astype(int)
    g = np.random.default_rng(20261231)
    bad = moved = 0
    for w in g.choice(len(T), draws, replace=False):
        k = (T[w] - START) // 60  # candles 0 to k-1 have closed at T
        for one_too_far in (0, 1):  # with 1 the last closed minute is spoiled too: the check has to notice that
            q = p.copy()
            x = np.sort(q[:, k - one_too_far :] * g.uniform(0.5, 2, (4, p.shape[1] - k + one_too_far)), 0)
            q[:, k - one_too_far :] = np.where(g.random(x.shape[1]) < 0.5, x[[1, 3, 0, 2]], x[[2, 3, 0, 1]])  # green or red
            if one_too_far:
                moved += (votes(q, T[w : w + 1])[0] != V[w]).any()
            else:
                past = T <= T[w]
                bad += (votes(q, T[past]) != V[past]).sum()
    print(f"{draws} windows, every candle that closes after T spoiled: {bad} votes changed")
    print(f"power of the check: spoiling the last closed minute as well changed votes in {moved} of {draws} windows")
    s = np.load(DATA / "out/s_c.npy", mmap_mode="r")
    same = np.abs(s[T - 1773532800 - 1] / p[3][(T - START) // 60 - 1] - 1) < 1e-7
    print("close of the last candle = last trade before T in the one-second file:", int(same.sum()), "of", len(T))


def row(name: str, v: np.ndarray, y: np.ndarray, mid: np.ndarray, T: np.ndarray, w: stats.Days) -> dict:
    """How often the side of `v` was right when it spoke, against what Kalshi's middle price gave that side."""
    s = v != 0
    right, price = np.where(v > 0, y == 1, y == 0).astype(float), np.where(v > 0, mid, 1 - mid)
    d, n = np.where(s, right - price, 0.0), int(s.sum())
    r = dict(name=name, n=n, up=int((v > 0).sum()))
    if not n:
        return r | dict(p=1.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        b = w.ratio(d, s.astype(float))
    r |= dict(right=100 * float(right[s].mean()), price=100 * float(price[s].mean()), diff=100 * float(d[s].mean()))
    r["lo"], r["hi"] = (100 * x for x in stats.rng(b[np.isfinite(b)]))
    for k, q in (("half1", T < FOLDS[1][1]), ("half2", T >= FOLDS[1][1])):
        r[k] = 100 * float(d[s & q].mean()) if (s & q).any() else None
    e = np.bincount(w.inv[s], d[s] - d[s].mean())
    days = len(np.unique(w.inv[s]))
    r["t"] = float(d[s].mean() / (np.sqrt(days / (days - 1) * (e**2).sum()) / n)) if n >= FEWEST and days > 1 else 0.0
    r["p"] = float(2 * student.sf(abs(r["t"]), days - 1)) if r["t"] else 1.0
    return r


def table() -> None:
    d, V = saved()
    q = (d["T"] >= FOLDS[0][0]) & (d["T"] < FOLDS[-1][1])
    y, T, mid = d["y"][q], d["T"][q], d["mid"][q]
    w = stats.Days(T)
    R = [row(k, v, y, mid, T, w) for k, v in zip(NAMES + SUMS, np.column_stack([V, sums(V)])[q].T, strict=True)]
    for r, z in zip(R, false_discovery_control([r["p"] for r in R]), strict=True):
        r["fdr"] = float(z)
    favourite = row("always Kalshi's side (not counted among the tries)", np.where(mid >= 0.5, 1, -1), y, mid, T, w)
    R.sort(key=lambda r: -r.get("t", 0))
    found = [r["name"] for r in R if r["fdr"] < 0.05]
    (DIR / "table.json").write_text(json.dumps(dict(windows=int(q.sum()), days=len(w.u), tries=len(R), rows=R, favourite=favourite, found=found), indent=1) + "\n")
    print(f"{q.sum()} windows, {len(w.u)} days, {len(R)} rows. In 100: right, Kalshi's price, difference and its 95% range, May-Jun, Jul-Aug")
    f = lambda x: "     -" if x is None else f"{x:6.2f}"  # noqa: E731
    for r in [*R, favourite]:
        if r["n"]:
            print(f"{r['name']:18s} {r['n']:5d} {f(r['right'])} {f(r['price'])} {r['diff']:+6.2f} [{r['lo']:+6.2f}, {r['hi']:+6.2f}] {f(r['half1'])} {f(r['half2'])}  p {r['p']:.4f} fdr {r.get('fdr', 1):.3f}")
    print("rows seen in fewer than", FEWEST, "windows:", [(r["name"], r["n"]) for r in R if r["n"] < FEWEST])
    print("p below 5%:", sum(r["p"] < 0.05 for r in R), "of", len(R), "; survive a false discovery rate of 5%:", found or "none")


def test() -> None:
    from .round2 import evaluate

    d, V = saved()
    note = "40 candle setups on 1, 3, 5 and 15 minute charts, up votes minus down votes, the books' side"
    print(json.dumps(evaluate("R8b", d["tick"], sums(V), SUMS, threads=1, note=note), indent=1))


if __name__ == "__main__":
    for step in sys.argv[1:]:
        dict(votes=save_votes, check=check, table=table, test=test)[step]()
