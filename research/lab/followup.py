"""Numbers asked for by the reviewers after the opening. They explain the result; none of them is a new claim or a new choice.
python -m research.lab.followup"""

from __future__ import annotations

import datetime as dt
import json

import numpy as np

from . import data, money, stats
from . import incumbent as inc
from .ablation import MAY, rebuild
from .paths import DATA, PRIMARY, RESULTS, SPLIT

DRAWS = 10_000


def points(a: np.ndarray, b: np.ndarray, t: np.ndarray) -> dict:
    """Right calls of a minus right calls of b, in points, with the day range."""
    d = a - b
    return dict(n=len(d), points=float(100 * d.mean()), points_range=stats.rng(100 * stats.Days(t, DRAWS).mean(d)))


def short(s: dict) -> dict:
    return {k: s[k] for k in ("trades", "won", "needed", "paid", "cents_per_trade", "cents_per_trade_range", "total_dollars") if k in s}


def old_bot_fixes() -> dict:
    """What two small changes would do to the old bot, one after the other. They overlap."""
    z, r = np.load(DATA / "out/old10.npz"), data.results()
    y = np.array([float(r[t] == "yes") for t in z["tick"]])
    out = {}
    for name, q in (("building period", (z["T"] >= MAY) & (z["T"] + 600 <= SPLIT)), ("unseen windows", z["T"] + 600 > SPLIT)):
        h, mid, t, v = z["hist"][q].astype(float), z["mid"][q], z["T"][q], y[q]
        c, half = {}, {}
        for k, off in (("as it is", ()), ("without chart indicators", ("technical",)), ("without momentum", ("momentum",))):
            keep = np.ones(18)
            for n in off:
                keep[inc.SIG.index(n)] = 0
            p = rebuild(h, mid, inc.W, keep)[:, 0]
            tie = np.round(p, 4) == 0.5
            half[k] = float(tie.mean())
            c[k] = stats.correct(p, v)
            c[k + ", Kalshi's side at 50%"] = np.where(tie, stats.correct(mid, v), c[k])
        a, k50 = c["as it is"], c["as it is, Kalshi's side at 50%"]
        out[name] = dict(windows=len(v), right={k: float(x.mean()) for k, x in c.items()}, says_half=half, kalshi_side_at_half=points(k50, a, t), without_chart_indicators=points(c["without chart indicators"], a, t),
                         without_momentum=points(c["without momentum"], a, t), chart_indicators_on_top=points(c["without chart indicators, Kalshi's side at 50%"], k50, t))
    return out


def main() -> None:
    z = dict(np.load(DATA / "out/unseen_paired.npz"))
    old, new, mid, y, t = z["old"], z["new"], z["mid"], z["y"], z["T"]
    co, cn, ck, tie = stats.correct(old, y), stats.correct(new, y), stats.correct(mid, y), np.round(old, 4) == 0.5
    R: dict = dict(old_bot_fixes=old_bot_fixes())
    R["where_the_gain_is"] = dict(
        extra_right_calls=int(cn.sum() - co.sum()), extra_right_calls_of_kalshis_price=int(ck.sum() - co.sum()), kalshis_price_against_old=stats.compare(old, mid, y, t, draws=DRAWS)["uplift"],
        extra_where_old_said_half=int(cn[tie].sum() - co[tie].sum()), windows_old_said_half=int(tie.sum()),
        where_old_did_not_say_half={k: v for k, v in stats.compare(old[~tie], new[~tie], y[~tie], t[~tie], draws=DRAWS).items() if k in ("n", "acc_old", "acc_new", "uplift", "uplift_range", "points", "points_range")},
        new_and_kalshi_name_another_side=int(((new >= 0.5) != (mid >= 0.5)).sum()))
    # the replay is not the real bot: add that doubt to the range
    f = json.loads((RESULTS / "replay_fidelity.json").read_text())
    H = json.loads((RESULTS / "holdout.json").read_text())["primary"]["result"]
    n, differ = f["windows"], round(f["windows"] * (1 - f["same_side_public_inputs"]))
    room = 100 * 1.96 * differ**0.5 / n
    day = (H["points_range"][1] - H["points_range"][0]) / 2
    wide = (room**2 + day**2) ** 0.5
    R["against_the_real_bot"] = dict(room_of_the_replay_points=room, points=H["points"], points_range=[H["points"] - wide, H["points"] + wide], uplift_range=[(H["points"] + s * wide) / H["acc_old"] for s in (-1, 1)],
                                     how="the day range and the room of the replay on 541 saved forecasts, added as squares")
    # the old bot with both small changes: right more often, still no money
    old10 = np.load(DATA / "out/old10.npz")
    p2 = rebuild(old10["hist"].astype(float), old10["mid"], inc.W, np.array([float(s != "technical") for s in inc.SIG]))[:, 0]
    at = {int(v): i for i, v in enumerate(old10["T"])}
    p2 = np.array([p2[at[int(v)]] for v in t])
    p2 = np.where(np.round(p2, 4) == 0.5, mid, p2)
    R["old_bot_with_both_fixes"] = dict(windows=len(t), right=float(stats.correct(p2, y).mean()), money=short(money.summary(money.trades(p2, z["bid"], z["ask"], y), t, DRAWS)))
    # the old bot with its own price limits, 40 to 50 cents
    q = z["opinion"].astype(bool)
    a = money.trades(np.where(q, old, 0.5), z["bid"], z["ask"], y)
    a = {k: v[q] for k, v in a.items()}
    ok = a["ok"] & (np.nan_to_num(a["pay"]) >= 0.40 - 1e-9) & (np.nan_to_num(a["pay"]) <= 0.50 + 1e-9)
    b = {k: (v & ok if v.dtype == bool else np.where(ok, v, np.nan if k == "pay" else 0)) for k, v in a.items()}
    R["old_bot_money"] = dict(only_with_an_opinion=short(money.summary(a, t[q], DRAWS)), and_only_40_to_50_cents=short(money.summary(b, t[q], DRAWS)))
    R["lead_under_50_cents"], R["lead_buys_a_day_by_month"], R["new_forecast_under_50_cents"] = {}, {}, {}
    for name, kind in (("building period", "walk"), ("unseen windows", "unseen")):
        w = dict(np.load(DATA / f"out/{kind}_{PRIMARY}.npz"))
        g = (w["p"], w["bid"], w["ask"], w["y"])
        r = money.trades(*g, margin=0.02)
        R["lead_under_50_cents"][name] = short(money.summary(money.trades(*g, margin=0.02, cap=0.50), w["T"], DRAWS)) | dict(share_of_all_lead_buys_above_50_cents=float(np.mean(r["pay"][r["ok"]] > 0.50)))
        R["new_forecast_under_50_cents"][name] = short(money.summary(money.trades(*g, cap=0.50), w["T"], DRAWS))
        mon = np.array([dt.datetime.fromtimestamp(s, dt.UTC).strftime("%Y-%m") for s in w["T"]])
        for m in sorted(set(mon)):
            R["lead_buys_a_day_by_month"][m] = round(float(r["ok"][mon == m].sum() / len(np.unique(w["T"][mon == m] // 86400))), 1)
    (RESULTS / "followup.json").write_text(json.dumps(R, indent=1) + "\n")
    print(json.dumps(R, indent=1))


if __name__ == "__main__":
    main()
