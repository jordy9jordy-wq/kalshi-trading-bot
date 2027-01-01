"""The forecast of strategy two, made only from inputs the running bot has at that second (rules in research/strategy_two.md).

    python -m research.lab.live test      # V1 and V2 against blend-1 and Kalshi's price on May to August, 10 and 7 minutes left
    python -m research.lab.live old       # the whole rule, and the old strategy on the same windows
    python -m research.lab.live export    # writes config/strategy_two_forecast.json, the one the bot loads
"""

from __future__ import annotations

import json
import sys

import numpy as np

from . import data, models, money, stats
from .paths import DATA, RESEARCH
from .walk import FOLDS

LOOKS = (10, 7)
FORECAST = RESEARCH.parent / "config/strategy_two_forecast.json"
LIVE = [
    "k_logit", "k_spread", "k_dlogit1", "k_dlogit2", "k_dlogit3", "k_hi", "k_lo",
    "dist_bp", "z300", "z900", "z3600", "z", "fv", "fv_gap", "lvol", "vr_5_60", "vr_1_15",
    "r5", "r15", "r30", "r60", "r180", "r300", "r900", "r3600", "pe60", "pe300", "pe900", "rngpos", "twap_gap",
    "h_sin", "h_cos", "weekend", "prev1", "prev2", "prev3", "streak",
]  # fmt: skip


def fit(X: np.ndarray, y: np.ndarray, names: list[str], trees: bool, threads: int = 2) -> dict:
    parts = [models.fit_ridge(X, y, names, LIVE, 0.003), models.fit_ridge(X, y, names, models.BASE, 100.0)]
    return dict(name="live-1", names=list(names), n_train=int(len(y)), parts=parts + ([models.fit_gbm(X, y, names, LIVE, threads)] if trees else []))


def walk(mark: int) -> dict:
    d = data.load(mark)
    X, y, T, n = d["X"], d["y"], d["T"], d["names"]
    P = {k: np.full(len(y), np.nan) for k in ("V1", "V2", "blend1")}
    for a, b in FOLDS:
        tr, te = T < a - 86400, (T >= a) & (T < b)
        P["V1"][te] = models.predict(fit(X[tr], y[tr], n, False), X[te], n)
        P["V2"][te] = models.predict(fit(X[tr], y[tr], n, True), X[te], n)
        P["blend1"][te] = models.predict(models.fit_candidate(X[tr], y[tr], n, 2), X[te], n)
    q = np.isfinite(P["V1"])
    return dict(tick=d["tick"][q], T=T[q], close=d["close"][q], y=y[q], mid=d["mid"][q], bid=d["bid"][q], ask=d["ask"][q], **{k: v[q] for k, v in P.items()})


def test() -> None:
    R = {}
    for m in LOOKS:
        z = walk(m)
        np.savez_compressed(DATA / f"out/live_{m}.npz", **z)
        w, y = stats.Days(z["T"]), z["y"]
        r = R[m] = dict(windows=len(y), right={k: 100 * float(stats.correct(z[k], y).mean()) for k in ("mid", "V1", "V2", "blend1")})
        for a, b in (("V1", "mid"), ("V2", "V1"), ("V1", "blend1")):
            e = stats.brier(z[a], y) - stats.brier(z[b], y)
            r[f"error {a} minus {b}"] = [1e4 * float(e.mean()), *(1e4 * x for x in stats.rng(w.mean(e)))]
        for k in ("V1", "V2", "blend1"):
            for name, cap in (("50 cents or less", 0.50), ("any price", None)):
                s = money.summary(money.trades(z[k], z["bid"], z["ask"], y, margin=0.02, cap=cap), z["T"])
                r[f"money {k}, {name}"] = {c: s.get(c) for c in ("trades", "won", "needed", "cents_per_trade", "cents_per_trade_range")}
        print(m, json.dumps(r, indent=1), flush=True)
    (DATA / "out/live_test.json").write_text(json.dumps(R, indent=1))


def rule(cap: float | None = 0.50, kind: str = "live", favorite: bool = False) -> dict:
    """The whole rule on May to August: a look with 10 minutes left and, without a buy, one with 7. One entry a window.
    kind: live = taught and fed with Binance's prices, taught_walk = both Coinbase's, through the bot's own code. favorite: only the side Kalshi's price favors."""
    a, b = (np.load(DATA / f"out/{kind}_{m}.npz") for m in LOOKS)
    ta, tb = (money.trades(z["V1"], z["bid"], z["ask"], z["y"], margin=0.02, cap=cap and cap + 1e-9) for z in (a, b))
    if favorite:
        for t, z in ((ta, a), (tb, b)):
            t["ok"] = t["ok"] & (t["side"] == np.sign(np.round(z["bid"] + z["ask"] - 1, 6)))
            t |= {k: np.where(t["ok"], t[k], 0.0) for k in ("gross", "fee", "net")}
    at = {t: i for i, t in enumerate(b["tick"])}
    j = np.array([at.get(t, -1) for t in a["tick"]])
    late = ~ta["ok"] & (j >= 0) & tb["ok"][j]
    tr = {k: np.where(late, tb[k][j], ta[k]) for k in ("side", "pay", "win", "gross", "fee", "net")} | dict(ok=ta["ok"] | late)
    return dict(tick=a["tick"], T=a["T"], y=a["y"], late=late, trades=tr)


def against_old(kind: str = "live", cap: float = 0.50, favorite: bool = False) -> dict:
    """Strategy two beside the old one on May to August. The old forecast was replayed on about one window in eight of these months, with 10 minutes
    left. Its bet here: its side at 40 to 50 cents when its own signals say something and it beats price plus fee, held to the end. Left out: its smallest
    edge, quiet hours and path filter, other moments, resting fills, take-profit and stop, its other bets, bet sizes. With those filters it buys less."""
    r = rule(cap, kind, favorite)
    R = dict(strategy_two=money.summary(r["trades"], r["T"]), over_50_too=money.summary(rule(None, kind, favorite)["trades"], r["T"]), late=int(r["late"].sum()))
    t, w = r["trades"], stats.Days(r["T"])
    cost = np.where(t["ok"], np.nan_to_num(t["pay"]) + t["fee"], 1.0)
    each = np.where(t["ok"], t["net"] / cost, 0.0)  # the same dollars on every buy instead of the same contracts
    R["for_each_dollar_bet"] = [100 * float(each[t["ok"]].mean()), *(100 * x for x in stats.rng(w.sums(each) / np.maximum(w.sums(t["ok"].astype(float)), 1)))]
    z = np.load(DATA / "out/old10.npz")
    old = {t: (p, r != 0.5) for t, p, r in zip(z["tick"], z["p"], z["raw"], strict=True)}
    k = np.array([i for i, t in enumerate(r["tick"]) if t in old])
    q = np.load(DATA / f"out/{kind}_10.npz")
    p, says = (np.array([old[t][c] for t in q["tick"][k]]) for c in (0, 1))
    o = money.trades(p, q["bid"][k], q["ask"][k], q["y"][k], cap=0.50)
    ok = o["ok"] & (o["pay"] >= 0.40) & says
    o = o | dict(ok=ok) | {c: np.where(ok, o[c], 0.0) for c in ("net", "gross", "fee")}
    n = {c: v[k] for c, v in r["trades"].items()}
    w = stats.Days(r["T"][k])
    d = n["net"] - o["net"]
    R["same_windows"] = dict(windows=len(k), old=money.summary(o, r["T"][k]), two=money.summary(n, r["T"][k]), cents_a_window_better=[100 * float(d.mean()), *(100 * x for x in stats.rng(w.mean(d)))],
                             never_buying_better=[-100 * float(o["net"].mean()), *sorted(-100 * x for x in stats.rng(w.mean(o["net"])))])
    R["curves"] = dict(T=r["T"][k].tolist(), old=o["net"].tolist(), two=n["net"].tolist())
    return R


def show_rule() -> None:
    R = against_old()
    R.pop("curves")
    (DATA / "out/live_rule.json").write_text(json.dumps(R, indent=1))
    show = lambda s: {c: s.get(c) for c in ("windows", "trades", "won", "needed", "cents_per_trade", "cents_per_trade_range", "cents_per_window", "worst_fall_dollars")}  # noqa: E731
    print(json.dumps({"two, May to August": show(R["strategy_two"]), "any price": show(R["over_50_too"]), "from the second look": R["late"], "same windows, old": show(R["same_windows"]["old"]), "same windows, two": show(R["same_windows"]["two"]), "better by, cents a window": R["same_windows"]["cents_a_window_better"], "never buying is better by": R["same_windows"]["never_buying_better"], "for each dollar bet": R["for_each_dollar_bet"]}, indent=1))


def short(x: object) -> object:
    return {k: short(v) for k, v in x.items()} if isinstance(x, dict) else [short(v) for v in x] if isinstance(x, list) else float(f"{x:.8g}") if isinstance(x, float) else x


def write(name: str, minutes: dict, learned_on: str = "windows closing Mar 18 to Aug 31 2026") -> None:
    """The file the bot loads: what each part learned, 10 and 7 minutes left."""
    M = {str(m): dict(windows=k["n_train"], parts=[{c: p[c] for c in ("cols", "mean", "scale", "coef", "intercept")} for p in k["parts"]]) for m, k in minutes.items()}
    FORECAST.write_text(json.dumps(short(dict(name=name, learned_on=learned_on, rules="research/strategy_two.md", minutes_left=M)), indent=1) + "\n")


def export() -> None:
    """V1, learned on every window that closed up to Aug 31 2026."""
    M = {}
    for m in LOOKS:
        d = data.load(m)
        M[m] = fit(d["X"], d["y"], d["names"], False)
    write("live-1", M)


if __name__ == "__main__":
    {"test": test, "old": show_rule, "export": export}[sys.argv[1]]()
