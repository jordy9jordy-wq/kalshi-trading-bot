"""Writes the records people read: every test in one table, the luck check, the sources. All numbers come from result files.
python -m research.lab.records"""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import shutil

from pathlib import Path

import numpy as np

from . import data, holdout, stats
from .paths import DATA, MARKS, PRIMARY, RESEARCH, RESULTS

COPIES = ("search.json", "extra.json", "perm.json", "walk.json", "ablation_older.json", "ablation_unseen.json", "money_older.json")  # small result files, kept with the code

FAMILY = {  # name in the ladder -> (test, plain name, the handoff's own number, what it is made of, where it came from)
    "+order_flow": ("E04", "Buying against selling, volume jumps, absorption", "A01 A03 A04", "taker buying over 10 s to 60 min, volume surprise, absorption", "P01 P05 V03P V07"),
    "+book": ("E05", "Futures order book, bids against asks", "A01 A02", "Binance futures depth within 1%, level and 5-minute change", "P01 P02 V01-05"),
    "+kalshi_moves": ("E06", "Kalshi's own price moves, spread and volume", "A06", "one to three minute change, high, low, spread, volume", "P02 P18 P23"),
    "+other_coins": ("E07", "ETH, SOL, XRP, DOGE and BNB", "C01 C02 A05", "returns ahead of Bitcoin and futures buyers over 5 minutes", "P04 P23 V01-22"),
    "+futures": ("E08", "Funding, futures premium, open interest", "C04", "premium level and change, funding, open interest change, long and short accounts", "V03P V01-14"),
    "+trend": ("E09", "Trend and momentum, 10 seconds to 4 hours", "C05", "returns over nine spans, straightness of the path, place in the range", "P08 V08 V09 V01-10"),
    "+regime": ("E10", "How wild it is, hour and weekday", "C06", "volatility level and three ratios, hour, weekend", "V09-06 V09-14 P22"),
    "+earlier_windows": ("E11", "Results of the windows before", "C05", "last three results and the streak", "V09-03 V09-04"),
    "+distance": ("E02b", "Distance from the line with four volatility clocks", "B2 B3", "distance over expected movement, volatility over 5 min to 1 day", "P16 V01"),
}
OTHER = {
    "kalshi_recal": ("E03", "Kalshi's price, stretched to its own past", "B1", "one straight correction of the log odds", "P15 P20", "logistic regression"),
    "fair_value": ("E02", "Fair value alone: distance, time and wildness", "B2 B3", "price of the 60-second settlement average", "P16 V01", "formula, no fitting"),
    "kalshi+fv": ("E02a", "Kalshi's price with fair value", "B2 B4", "two inputs", "P16 V01", "logistic regression"),
    "all_ridge": ("E12a", "All 77 inputs, straight model", "B4", "all 77", "V03 V03P", "logistic regression, strongly held back"),
    "gbm_all": ("E12b", "All 77 inputs, small trees", "model ladder 2", "all 77", "V03P V08 P22", "LightGBM, 150 rounds, 3 seeds"),
    "gbm_small": ("E12c", "18 chosen inputs, small trees", "model ladder 2", "Kalshi, distance, recent moves", "V03P", "LightGBM, 150 rounds, 3 seeds"),
    "gbm_no_kalshi": ("E12d", "Small trees that may not see Kalshi's price", "model ladder 2", "Bitcoin data only", "V03P", "LightGBM, 300 rounds, 3 seeds"),
}
EXTRA = {
    "place in the last 15 and 60 minutes": ("E09a", "Place in the last 15 and 60 minutes (IBS)", "C05"),
    "distance from recent highs and lows": ("E09b", "Distance from the highs and lows of 2 hours to a day", "C05"),
    "BTC against ETH and SOL (pairs)": ("E20", "Pairs: the gap to ETH and to SOL", "C03"),
    "Kalshi price, corrected by past hit rates": ("E03a", "Kalshi's price, corrected by past hit rates", "B1"),
}
COLS = ["experiment_id", "handoff_id", "what", "hypothesis", "inputs", "model", "source_refs", "period", "minutes_left", "windows", "trials", "baseline",
        "accuracy", "points", "points_low", "points_high", "brier", "brier_diff_e4", "brier_low_e4", "brier_high_e4", "over_base_e4", "over_base_low_e4",
        "over_base_high_e4", "result", "verdict", "status", "limitations", "null_method", "command", "code_hash", "data_hash", "artifact", "in_list"]
LADDER = "python -m research.lab.ladder"
OLDER = "May to Aug 2026, each month by a model trained up to a day before it"


def score(p: np.ndarray, w: dict, base: np.ndarray, D: stats.Days) -> dict:
    y, k = w["y"], w["kalshi"]
    c, b, o = stats.correct(p, y) - stats.correct(k, y), stats.brier(p, y) - stats.brier(k, y), stats.brier(p, y) - stats.brier(base, y)
    lo, hi = stats.rng(100 * D.mean(c))
    bl, bh = stats.rng(1e4 * D.mean(b))
    ol, oh = stats.rng(1e4 * D.mean(o))
    return dict(windows=len(y), accuracy=stats.correct(p, y).mean(), points=100 * c.mean(), points_low=lo, points_high=hi, brier=stats.brier(p, y).mean(),
                brier_diff_e4=1e4 * b.mean(), brier_low_e4=bl, brier_high_e4=bh, over_base_e4=1e4 * o.mean(), over_base_low_e4=ol, over_base_high_e4=oh)


def words(s: dict) -> str:
    return f"{100 * s['accuracy']:.2f}% right ({s['points']:+.2f} points), error {s['brier_diff_e4']:+.1f} [{s['brier_low_e4']:+.1f}, {s['brier_high_e4']:+.1f}]"


def judge(s: dict) -> tuple[str, str]:
    if s["brier_low_e4"] > 0:
        return "Lost: worse chances than Kalshi's price", "REJECTED"
    if s["brier_high_e4"] < 0 and s["over_base_high_e4"] < 0:
        return "Helped on the building period", "EXPLORATORY"
    if s["brier_high_e4"] < 0:
        return "Better than Kalshi's price, adds nothing sure on top of fair value", "EXPLORATORY"
    return "Not shown either way", "EXPLORATORY"


def ladder_rows() -> tuple[list[dict], dict, stats.Days]:
    z = dict(np.load(DATA / "out/wf_10.npz"))
    d = data.load(PRIMARY)
    at = {str(t): i for i, t in enumerate(d["tick"])}
    T = d["T"][[at[str(t)] for t in z["tick"]]]
    assert (d["y"][[at[str(t)] for t in z["tick"]]] == z["y"]).all()
    z["T"], D, R = T, stats.Days(T, 10_000), []
    for k, (e, name, hid, inputs, src) in FAMILY.items():
        s = score(z[k], z, z["kalshi+fv"], D)
        R.append(dict(experiment_id=e, handoff_id=hid, what=name, hypothesis="adds to Kalshi's price and fair value", inputs=inputs, model="logistic regression on Kalshi, fair value and these",
                      source_refs=src, trials=1, command=LADDER, artifact="out/wf_10.npz", in_list=1) | s)
    for k, (e, name, hid, inputs, src, model) in OTHER.items():
        s = score(z[k], z, z["kalshi+fv"], D)
        R.append(dict(experiment_id=e, handoff_id=hid, what=name, hypothesis="gives better chances than Kalshi's price", inputs=inputs, model=model, source_refs=src,
                      trials=1, command=LADDER, artifact="out/wf_10.npz", in_list=1) | s)
    s = score(z["blend"], z, z["kalshi+fv"], D)
    R.append(dict(experiment_id="E12", handoff_id="B4, model ladder 6", what="THE NEW FORECAST: the average of E02a, E12a and E12b", hypothesis="an average of three weak models is steadier than each",
                  inputs="all 77", model="mean of three log odds (blend-1)", source_refs="V01-27 V03P P22", trials=1, command="python -m research.lab.walk", artifact="out/walk_10.npz", in_list=1) | s)
    return R, z, D


def search_rows() -> list[dict]:
    S = json.loads((DATA / "search.json").read_text())
    S = S["trials"] if isinstance(S, dict) else S
    R = []
    for i, r in enumerate(S, 1):
        opt = ", ".join(f"{k} {v}" for k, v in r.items() if k not in ("families", "brier", "acc", "diff_vs_kalshi_x1e4", "folds", "kind"))
        R.append(dict(experiment_id=f"E14-{i:02d}", handoff_id="8.2", what=f"Setting {i} of {len(S)}: {'trees' if r['kind'] == 'gbm' else 'straight model'}, {opt}", hypothesis="a better setting exists",
                      inputs=" ".join(r["families"]), model=r["kind"], source_refs="P09 V01-24 V08", trials=1, accuracy=r["acc"], brier=r["brier"], brier_diff_e4=r["diff_vs_kalshi_x1e4"],
                      result=f"{100 * r['acc']:.2f}% right, error {r['diff_vs_kalshi_x1e4']:+.1f}; by month {', '.join(f'{v:+.1f}' for v in r['folds'])}",
                      verdict="Not better than the average of three", status="REJECTED", command="python -m research.lab.search", artifact="search.json", in_list=0))
    return R


def other_rows(z: dict, D: stats.Days) -> list[dict]:
    R = []
    X = json.loads((DATA / "extra.json").read_text())
    for r in X["ideas"]:
        if r["idea"] not in EXTRA:
            continue
        e, name, hid = EXTRA[r["idea"]]
        s = dict(windows=r["n"], accuracy=r["accuracy"], points=r["points"], points_low=r["points_range"][0], points_high=r["points_range"][1], brier=r["brier"], brier_diff_e4=r["brier_diff"],
                 brier_low_e4=r["brier_range"][0], brier_high_e4=r["brier_range"][1], over_base_e4=r["over_base"], over_base_low_e4=r["over_base_range"][0], over_base_high_e4=r["over_base_range"][1])
        R.append(dict(experiment_id=e, handoff_id=hid, what=name, hypothesis="adds to Kalshi's price and fair value", inputs=r["idea"], model="logistic regression" if e != "E03a" else "isotonic steps",
                      source_refs=r["source"], trials=1, command="python -m research.lab.extra", artifact="extra.json", in_list=1) | s)
    f = DATA / "out/nn10.npy"
    if f.exists():
        p = np.load(f)
        p = p[np.isfinite(p)]
        if len(p) == len(z["y"]):
            R.append(dict(experiment_id="E13", handoff_id="model ladder 3", what="Small neural net on the last 10 minutes, second by second", hypothesis="shapes in the raw trades add to Kalshi's price",
                          inputs="price, taker buying, volume and distance in 5-second steps", model="1D convolution net, 3 seeds, early stop", source_refs="V02 V03 V04 V07 P03", trials=3,
                          command="python -m research.lab.neural", artifact="out/nn10.npy", in_list=1) | score(p, z, z["kalshi+fv"], D))
    return R


def monthly() -> str:
    r = json.loads((RESULTS / "monthly.json").read_text())
    return f"Learning again every month changed the error by {1e4 * r['brier_diff']:+.1f} [{1e4 * r['brier_range'][0]:+.1f}, {1e4 * r['brier_range'][1]:+.1f}] against learning once"


def opened() -> dict | None:
    return json.loads(holdout.OUT.read_text()) if holdout.OUT.exists() else None


def cents(r: dict, k: str = "cents_per_trade") -> str:
    return f"{r[k]:+.2f} [{r[k + '_range'][0]:+.2f}, {r[k + '_range'][1]:+.2f}]"


def after_opening() -> dict[str, dict]:
    """What the one look says, by test. Empty as long as the unseen windows are closed."""
    H = opened()
    if H is None:
        return {}
    m, k, F = H["primary"]["result"], H["marks"][str(PRIMARY)]["against_kalshi"], H["refit_monthly"]["against_kalshi"]
    a, b = H["money_paired"]["new"]["main"], H["money_all"][str(PRIMARY)]["main"]
    U = {s["signal"]: s for s in json.loads((DATA / "ablation_unseen.json").read_text())["signals"]}["technical"]
    top = json.loads((RESULTS / "followup.json").read_text())["old_bot_fixes"]["unseen windows"]["chart_indicators_on_top"]
    e = lambda r: f"{1e4 * r['brier_diff']:+.1f} [{1e4 * r['brier_range'][0]:+.1f}, {1e4 * r['brier_range'][1]:+.1f}]"  # noqa: E731
    return {
        "E12": dict(more=f"Unseen windows: {m['uplift']:+.1f}% more right calls than the old bot [{m['uplift_range'][0]:+.1f}, {m['uplift_range'][1]:+.1f}] on {m['n']:,}; error against Kalshi's price {e(k)} on {k['n']:,}",
                    verdict="Better than the old bot, not better than Kalshi's price", status="OOS TESTED"),
        "E16": dict(more=f"On the unseen windows right {100 * U['right_when_active']:.0f}%, without them {U['without_points']:+.1f} points [{U['without_points_range'][0]:+.1f}, {U['without_points_range'][1]:+.1f}]. "
                    f"Most of that is the 50% answers: once those take Kalshi's side, leaving the indicators out adds {top['points']:+.1f} [{top['points_range'][0]:+.1f}, {top['points_range'][1]:+.1f}]",
                    verdict="Chart indicators point the right way half the time. Taking them out helps in both periods, but after the 50% fix the rest is not shown", status="OOS TESTED"),
        "E18": dict(more=f"Unseen windows, cents a trade after fees: {cents(a)} on the {a['windows']:,} matched windows, {cents(b)} on all {b['windows']:,}", verdict="No profit", status="OOS TESTED"),
        "E19": dict(more=f"Unseen windows, learned again every month, error against Kalshi's price: {e(F)}", status="OOS TESTED"),
    }


def lead_row() -> list[dict]:
    f = RESULTS / "lead.json"
    if not f.exists():
        return []
    r = json.loads(f.read_text())
    a, b = r["periods"]["building period"], r["periods"]["unseen windows"]
    c = json.loads((RESULTS / "followup.json").read_text())["lead_under_50_cents"]
    ca, cb = c["building period"], c["unseen windows"]
    return [dict(experiment_id="E21", handoff_id="12", what="Buy only when the forecast beats price plus fee by 2 cents, 10 minutes left", hypothesis="found after the opening, among 30 money numbers", source_refs="E18", trials=30,
                 result=f"Cents a trade: {cents(a['at once'])} on the building period, {cents(b['at once'])} on the unseen windows; paid one minute later {cents(b['one minute later'])}. "
                 f"{100 * cb['share_of_all_lead_buys_above_50_cents']:.0f}% of the unseen buys cost more than 50 cents. At 50 cents or less: {cents(ca)} on {ca['trades']} and {cents(cb)} on {cb['trades']}", period="May 1 to Dec 29 2026", windows=a["at once"]["windows"] + b["at once"]["windows"],
                 verdict=f"A lead, not proven, and at 50 cents or less not shown. Both are counted on new windows on paper, judged at {r['judged_at_new_trades']:,} trades", status="EXPLORATORY", command="python -m research.lab.lead", artifact="results_data/lead.json", in_list=1)]


ROUND_TWO = {  # idea -> (what, why it could help, versions a, b, c)
    "R1": ("Kalshi's own trades, second by second", "a big or hurried buyer may know something the quote does not show yet"),
    "R2": ("Kalshi's prices for other coins and for the hourly Bitcoin market", "the crowd's view may show there first"),
    "R3": ("Every single trade on the Binance futures market", "futures often move before the spot price"),
    "R4": ("A direction model trained on five years of Bitcoin minutes", "100 times more examples for a small effect"),
    "R5": ("More windows, and all moments of a window together", "the same inputs, learned from more cases"),
    "R7": ("Polymarket's price for the same 15 minutes", "two crowds may be right more often than one"),
    "R8A": ("The lab's chart strategies, as advice", "a strategy that lost as a trade may still correct a chance"),
    "R8B": ("The 40 candle setups, as advice", "a strategy that lost as a trade may still correct a chance"),
    "R8C": ("The setups from the 16 books, as advice", "a strategy that lost as a trade may still correct a chance"),
}

R8 = {"R8A": "r8_lab test", "R8B": "r8_candles test", "R8C": "r8_books test"}


def round_two_idea(k: str) -> tuple[str, str]:
    return ROUND_TWO.get(k) or ROUND_TWO[k[:2]]


def round_two_rows() -> list[dict]:
    """The new sources of round_two_protocol.md, three versions each, against blend-1. Written from out/r2, kept in results_data/round_two.json."""
    kept, R = RESULTS / "round_two.json", {}
    for f in sorted((DATA / "out/r2").glob("*.json")):
        d = json.loads(f.read_text())
        if len(f.stem) == 3 and "full_against_blend1" in d:
            R[f.stem.upper()] = {k: d[k] for k in ("note", "inputs", "windows_scored", "days", "right", "full_against_blend1", "full_against_kalshi", "small_against_price_fv", "small_against_kalshi", "verdict") if k in d}
    if R:
        kept.write_text(json.dumps(R, indent=1) + "\n")
    elif kept.exists():
        R = json.loads(kept.read_text())
    out = []
    for k, d in sorted(R.items()):
        what, why = round_two_idea(k)
        b, w = d["full_against_blend1"], d["full_against_blend1"]["error_range_95"]
        good, bad = w[1] < 0, w[0] > 0
        out.append(dict(experiment_id=k, handoff_id="round two", what=f"{what}, version {k[2].lower()}: {d['note']}", hypothesis=why, inputs=", ".join(d["inputs"]) if isinstance(d.get("inputs"), list) else "", source_refs="round_two_protocol.md", trials=1, windows=d["windows_scored"],
                        baseline="blend-1", result=f"Error against blend-1 {b['error_e4']:+.2f} [{w[0]:+.2f}, {w[1]:+.2f}], right calls {b['points']:+.2f} points",
                        verdict="A lead" if good else "Lost: worse with it" if bad else "Not shown either way: it ends here", status="EXPLORATORY" if not bad else "REJECTED", command=f"python -m research.lab.{R8.get(k) or 'r2_' + k[:2].lower()}", artifact="results_data/round_two.json"))
    return out


def strategy_rows() -> list[dict]:
    """Strategy two on May to August: the whole rule, the old strategy beside it, and other price caps."""
    f = DATA / "out/live_rule.json"
    if not f.exists():
        return []
    r, t = json.loads(f.read_text()), json.loads((DATA / "out/live_test.json").read_text())
    (RESULTS / "strategy_two.json").write_text(json.dumps(dict(rule=r, forecast=t), indent=1) + "\n")
    s, m = r["strategy_two"], r["same_windows"]
    b = m["cents_a_window_better"]
    common = dict(source_refs="strategy_two.md", period=OLDER, artifact="results_data/strategy_two.json", in_list=0)
    return [
        dict(experiment_id="S01", handoff_id="strategy two", what="Strategy two: one buy a window when the forecast beats price plus fee by 2 cents, 50 cents or less, held", hypothesis="trusting Kalshi's price until the forecast clearly beats it loses less", trials=1, windows=s["windows"], minutes_left="10, then 7",
             result=f"{cents(s)} a contract on {s['trades']} buys, won {100 * s['won']:.1f}%, needed {100 * s['needed']:.1f}%", verdict="Not shown either way. Counted on new windows on paper", status="EXPLORATORY", command="python -m research.lab.live old", **common),
        dict(experiment_id="S02", handoff_id="strategy two", what="Strategy two against the old strategy on the same windows, both at 50 cents or less", hypothesis="it is better", trials=1, windows=m["windows"], baseline="the old strategy, 10 minutes left",
             result=f"Old {cents(m['old'])} on {m['old']['trades']} buys, strategy two {cents(m['two'])} on {m['two']['trades']}. Better by {b[0]:+.2f} cents a window [{b[1]:+.2f}, {b[2]:+.2f}]", verdict="Not shown either way", status="EXPLORATORY", command="python -m research.lab.live old", **common),
    ]


def market_rows() -> list[dict]:
    """R10: strategy two's buys with the market and against it."""
    f = RESULTS / "r10_market.json"
    if not f.exists():
        return []
    R, out = json.loads(f.read_text()), []
    for i, (k, what, why) in enumerate((
        ("A with the market, held", "Follow the market: Kalshi's favorite at 80 cents or less when the forecast beats price plus fee by 2 cents, held", "the lead above 50 cents holds on windows it never saw"),
        ("B0 against it, held", "The other half: the side the market does not favor, 50 cents or less, held", "cheap sides are worth more than they cost"),
        ("B1 against it, scalp, out with 2 minutes left", "Against the market only as a scalp: offered 10 cents higher, out with 2 minutes left", "a quick turn pays"),
        ("B2 against it, scalp or held", "Against the market as a scalp: offered 10 cents higher, else held", "a quick turn pays"),
    ), 1):  # fmt: skip
        new, old = (R[b][k] for b in ("Dec 10 to Mar 18", "May to August"))
        say = lambda r: f"{r['cents']:+.1f} cents a contract [{r['range'][0]:+.1f}, {r['range'][1]:+.1f}] on {r['buys']} buys, won {r['won']:.1f}%, needed {r['needed']:.1f}%"  # noqa: E731
        good, bad = new["range"][0] > 0, new["range"][1] < 0
        more = new.get("more_than_held")
        out.append(dict(experiment_id=f"R10-{i}", handoff_id="round two", what=what, hypothesis=why, source_refs="round_two_protocol.md", trials=1, windows=new["windows"], minutes_left="10, then 7", period="Dec 10 2025 to Mar 18 2026, never used for this rule",
                        result=f"{say(new)}. May to August, where the rule was chosen: {say(old)}" + (f". Against holding the same buys {more[0]:+.1f} [{more[1]:+.1f}, {more[2]:+.1f}]" if more else ""),
                        verdict="Held on windows it never saw. A lead: new windows decide" if good else "Lost" if bad else "Lost against holding" if more and more[2] < 0 else "Not shown either way", status="EXPLORATORY" if good or not more else "REJECTED",
                        command="python -m research.lab.r10_market", artifact="results_data/r10_market.json", in_list=0))
    f = RESULTS / "r11_break_even.json"
    if f.exists():
        R = json.loads(f.read_text())
        say = lambda r: f"{r['cents']:+.1f} cents a contract [{r['range'][0]:+.1f}, {r['range'][1]:+.1f}] on {r['buys']} buys"  # noqa: E731
        new, old = (R[b]["only the extra buys, room 0 cents"] for b in ("May to August", "Dec 10 to Mar 18"))
        out.append(dict(experiment_id="R11-1", handoff_id="round two", what="Pay right up to break-even: the extra buys between break-even and 2 cents below it, Kalshi's favorite at 80 cents or less, held", hypothesis="a price just under break-even still pays",
                        source_refs="round_two_protocol.md", trials=1, windows=new["windows"], minutes_left="10, then 7", period="May to Aug 2026, each month by a model trained up to a day before it", result=f"{say(new)}. Not a judge, Dec 10 to Mar 18: {say(old)}",
                        verdict="Lost: the 2 cents stay" if new["range"][1] < 0 else "Not shown either way: the 2 cents stay", status="REJECTED", command="python -m research.lab.r10_market even", artifact="results_data/r11_break_even.json", in_list=0))
    f = RESULTS / "r10_late.json"
    if f.exists():
        R = json.loads(f.read_text())
        say = lambda b: f"{b}: {R[b]['closed in a minute, 10 left']:.0f} and {R[b]['closed in a minute, 7 left']:.0f}% gone in a minute, {R[b]['at once']['buys']} buys, at once {R[b]['at once']['cents']:+.1f}, a minute later {R[b]['a minute later']['cents']:+.1f} [{R[b]['a minute later']['range'][0]:+.1f}, {R[b]['a minute later']['range'][1]:+.1f}] cents"  # noqa: E731
        out.append(dict(experiment_id="R10-5", handoff_id="round two", what="Was Kalshi's price late? The same buys one minute later", hypothesis="the winter result comes from buying before a slow price has moved", source_refs="strategy_two.md", trials=1,
                        windows=R["Dec 10 to Mar 18"]["at once"]["windows"], minutes_left="10, then 7", period="Dec 10 2025 to Mar 18 2026 and May to Aug 2026, seen before", result=". ".join(map(say, R)),
                        verdict="Mostly yes last winter, little on May to August", status="EXPLORATORY", command="python -m research.lab.r10_market late", artifact="results_data/r10_late.json", in_list=0))
    return out


def offer_row() -> list[dict]:
    """R12: offer the buyer's price first, or pay at once."""
    f = RESULTS / "r12_offer.json"
    if not f.exists():
        return []
    R = json.loads(f.read_text())
    say = lambda r: f"{r[0]:+.1f} [{r[1]:+.1f}, {r[2]:+.1f}]"  # noqa: E731
    return [dict(experiment_id="R12-1", handoff_id="round two", what="Offer the buyer's price for 5 seconds before paying the seller's, on the 381 winter buys of R10", hypothesis="a waiting offer makes the buy cheaper", source_refs="round_two_protocol.md", trials=2, windows=8617, minutes_left="10, then 7", period="Dec 10 2025 to Mar 18 2026",
                 result=f"Cents a buy at real traders' prices: at once {say(R['pay_at_once'])}, offer first {say(R['offer_first'])}, difference {say(R['offer_minus_at_once'])}; counting any trade at our price as a fill {say(R['loose_minus_at_once'])}",
                 verdict="Offering first is not better: the bot pays at once", status="REJECTED", command="python -m research.lab.r12_offer", artifact="results_data/r12_offer.json", in_list=0)]


def taught_row() -> list[dict]:
    """The bot's forecast taught on Coinbase's prices, the ones it sees, against taught on Binance's."""
    f = RESULTS / "taught_coinbase.json"
    if not f.exists():
        return []
    R = json.loads(f.read_text())
    say = lambda r: f"{r[0]:+.2f} [{r[1]:+.2f}, {r[2]:+.2f}]"  # noqa: E731
    buy = lambda r: f"{r['buys']} buys at {r['cents']:+.1f} cents [{r['range'][0]:+.1f}, {r['range'][1]:+.1f}]"  # noqa: E731
    return [dict(experiment_id="S03", handoff_id="strategy two", what="The bot's forecast taught on Coinbase's prices instead of Binance's, both fed with Coinbase's", hypothesis="it is less wrong when taught on the prices it sees", source_refs="strategy_two.md", trials=1, windows=R["10"]["windows"], minutes_left="10 and 7",
                 period="May to Aug 2026, each month by a model trained up to a day before it", result=f"Error in ten-thousandths, Coinbase-taught minus Binance-taught: {say(R['10']['error Coinbase-taught minus Binance-taught'])} at 10 minutes, {say(R['7']['error Coinbase-taught minus Binance-taught'])} at 7. Not a judge, Kalshi's favorite at 80 cents or less: {buy(R['favorite V1'])} against {buy(R['favorite binance'])}",
                 verdict=f"The {R['goes into the bot']} one goes into the bot", status="EXPLORATORY", command="python -m research.lab.taught test", artifact="results_data/taught_coinbase.json", in_list=0)]


def filter_rows() -> list[dict]:
    """R9 and R9b: the old strategies' votes as a filter for the buys."""
    f, g = RESULTS / "r9_filter.json", RESULTS / "r9b_winter.json"
    if not (f.exists() and g.exists()):
        return []
    R, w, out = json.loads(f.read_text()), json.loads(g.read_text()), []
    say = lambda c: f"kept {c['kept']['buys']} at {c['kept']['cents']:+.1f}, skipped {c['skipped']['buys']} at {c['skipped']['cents']:+.1f}, difference {c['difference']:+.1f} [{c['range'][0]:+.1f}, {c['range'][1]:+.1f}] cents"  # noqa: E731
    common = dict(handoff_id="round two", hypothesis="buys against the old strategies' votes do worse", source_refs="round_two_protocol.md", minutes_left="10, then 7", in_list=0)
    for i, name in enumerate(("chart strategies", "candle setups", "book setups"), 1):
        c = {b: {k: v for k, v in R[b]["filters"].items() if k.startswith(name)} for b in R if R[b]["judged"]}
        won = any(v["range"][0] > 0 for b in c.values() for v in b.values())
        out.append(dict(experiment_id=f"R9-{i}", what=f"Skip a buy of strategy two when the {name} point the other way, or buy only when they agree", trials=4, windows=11624, period="May to Aug 2026, each month by a model trained up to a day before it",
                        result=". ".join(f"{b}, {k.split(', ')[1]}: {say(v)}" for b, x in c.items() for k, v in x.items()), verdict="Passed there, just, after 12 looks; sent to the winter windows (R9-4)" if won else "Not shown either way: it ends here", status="EXPLORATORY",
                        command="python -m research.lab.r9_filter", artifact="results_data/r9_filter.json", **common))
    out.append(dict(experiment_id="R9-4", what="The candle filter again, on the 381 winter buys of R10", trials=2, windows=w["all"]["windows"], period="Dec 10 2025 to Mar 18 2026, never used for this filter", result=f"{say(w['skip when against'])}. Only when they agree: {say(w['only when it agrees'])}",
                    verdict="Dropped: the difference is gone" if w["skip when against"]["difference"] <= 0 else "Not shown", status="REJECTED", command="python -m research.lab.r9_filter winter", artifact="results_data/r9b_winter.json", **common))
    return out


def flip_rows() -> list[dict]:
    """R13: the owner's flip gauge as an input, as a filter and as a reason for a third look."""
    f = RESULTS / "r13_flip.json"
    if not f.exists():
        return []
    R = json.loads(f.read_text())
    say = lambda r: f"{r[0]:+.1f} [{r[1]:+.1f}, {r[2]:+.1f}]"  # noqa: E731
    buy = lambda r: f"{r['buys']} at {say([r['cents'], *r['range']])}"  # noqa: E731
    a, b, c = R["R13a forecast"], R["R13b filter"]["choppy"], R["R13c third look"]
    common = dict(handoff_id="round two", source_refs="round_two_protocol.md", windows=a["10"]["windows"], period="May to Aug 2026, each month by a model trained up to a day before it", verdict="Not shown: it ends here", status="REJECTED", command="python -m research.lab.r13_flip", artifact="results_data/r13_flip.json", in_list=0)
    return [
        dict(experiment_id="R13-1", what="How often the lead flipped, the side it started on, how long this side is ahead: as inputs of the bot's forecast", hypothesis="a choppy window ends differently than its price says", trials=2, minutes_left="10 and 7",
             result=f"Error in ten-thousandths, against the forecast without them: {say(a['both together, plain'])}; with choppy times the price {say(a['both together, with price'])}", **common),
        dict(experiment_id="R13-2", what="Strategy two's buys in choppy windows (the lead flipped twice or more) against calm ones", hypothesis="the flipping makes them better or worse", trials=1, minutes_left="10, then 7",
             result=f"Choppy {buy(b['yes'])} cents, calm {buy(b['no'])}, difference {say(b['difference'])}", **common | dict(verdict="Not shown either way. Counted beside the main rule on new windows, without a say")),
        dict(experiment_id="R13-3", what="A third look in choppy windows without a buy so far: Kalshi's favorite at 80 cents or less, 2 cents cheap by the forecast, held", hypothesis="a choppy window settles later", trials=2, minutes_left="5 and 3",
             result=". ".join(f"{m} minutes left: choppy {buy(c[m]['choppy']['yes'])} cents, calm {buy(c[m]['choppy']['no'])}" for m in ("5", "3")), **common | dict(verdict="Not shown either way: it ends here")),
    ]


def delta_rows() -> list[dict]:
    """R14: long-run delta, buying minus selling added up over 4 hours to 30 days."""
    f, g, z = (RESULTS / f"r14_{x}.json" for x in ("delta", "open", "last"))
    if not (f.exists() and g.exists()):
        return []
    R, O = json.loads(f.read_text()), json.loads(g.read_text())
    say = lambda r: f"{r[0]:+.1f} [{r[1]:+.1f}, {r[2]:+.1f}]"  # noqa: E731
    buy = lambda r: f"{say([r['cents'], *r['range']])} cents on {r['buys']} buys"  # noqa: E731
    right = lambda r: f"{r['right']:.1f} in 100 [{r['range'][0]:.1f}, {r['range'][1]:.1f}] on {r['windows']} windows"  # noqa: E731
    err = lambda r: f"{r['error_e4']:+.2f} [{r['error_range_95'][0]:+.2f}, {r['error_range_95'][1]:+.2f}]"  # noqa: E731
    a, b, c, d = R["R14a direction"], R["R14b beside Kalshi's price"], R["R14c strategy two"], R["R14d follow it"]["the side of the plain 1-day delta"]["all"]
    year, binance = "Mar 19 to Aug 31 2026, learned on 2021 to 2024", "Jan 2025 to Aug 2026, learned on 2021 to 2024"
    common = dict(handoff_id="round two", source_refs="round_two_protocol.md", status="REJECTED", in_list=0, command="python -m research.lab.r14_delta", artifact="results_data/r14_delta.json")
    beside, buys = "R14e 1, the number beside Kalshi's first price", "R14e 2, strongest tenth, buy the number's side"
    later = dict(command="python -m research.lab.r14_delta open", artifact="results_data/r14_open.json")
    one, w, by = b["the model's number"], c["with or against the model's number"], "Buying minus selling on Binance, added up over 4 hours to 30 days"
    rows = [
        dict(experiment_id="R14-1", what=f"{by}: which way the next 15 minutes go", hypothesis="weeks of buying push the price on", trials=1, windows=a["judge"]["windows"], minutes_left="15", period=binance,
             result=f"Right {right(a['judge'])}. To pay at 50 cents it needs 51.75. It leans the other way: after hours of more buying, a little more often down", verdict="Real, but too small to pay", **common | dict(status="EXPLORATORY")),
        dict(experiment_id="R14-2", what=f"{by}: as an input of the forecast", hypothesis="it knows something Kalshi's price does not", trials=2, baseline="blend-1", windows=b["twelve readings"]["windows_scored"], minutes_left="10", period="May to Aug 2026, each month by a model trained up to a day before it",
             result=f"Error against blend-1, as one number {err(one['full_against_blend1'])}, as twelve readings {err(b['twelve readings']['full_against_blend1'])}", verdict="Not shown: it ends here", **common),
        dict(experiment_id="R14-3", what="Strategy two's buys with the long-run delta against those without it", hypothesis="the buys it agrees with do better", trials=2, windows=w["yes"]["windows"], minutes_left="10, then 7", period="May to Aug 2026, each month by a model trained up to a day before it",
             result=f"With it {buy(w['yes'])}, against it {buy(w['no'])}, difference {say(w['difference'])}", verdict="The same either way: it ends here", **common),
        dict(experiment_id="R14-4", what="Buy the side of the last day's delta with 10 minutes left, held", hypothesis="following the big flow pays", trials=1, windows=d["windows"], minutes_left="10", period="Mar 19 to Aug 31 2026", result=buy(d), verdict="Lost", **common),
        dict(experiment_id="R14-5", what=f"{by}: beside Kalshi's first price of a window", hypothesis="at the open the price does not hold it yet", trials=1, windows=O[beside]["windows"], minutes_left="14", period="May to Aug 2026, learned month by month from the past", result=f"Error in ten-thousandths {say(O[beside]['error_e4'])}", verdict="Not shown: it ends here", **common | later),
        dict(experiment_id="R14-6", what="Buy the long-run delta's side at the end of the first minute when it is at its strongest (1 window in 10), 80 cents or less, held", hypothesis="a strong lean is worth more than the fee", trials=1, windows=O[buys]["windows"], minutes_left="14", period=year, result=buy(O[buys]), verdict="Not shown either way", **common | later),
        dict(experiment_id="R14-7", what="Is it delta at all? The price moves of the same 4 hours to 30 days alone", hypothesis="the moves alone do as well", trials=1, windows=O["R14f price moves alone"]["windows"], minutes_left="15", period=binance, result=f"Moves alone right {right(O['R14f price moves alone'])}, delta alone {right(O['R14f delta alone'])}", verdict="Mostly the old habit that a rise of some hours comes back a little", **common | later),
    ]
    if z.exists():
        L = json.loads(z.read_text())
        t, m = L["ALL TOGETHER"], L["ALL TOGETHER, a minute later"]
        rows.append(dict(experiment_id="R14-8", what="The rule of R14-6 on windows it never saw: Bitcoin last winter, Ethereum, Solana and XRP since March", hypothesis="the 1.5 cents were not luck", trials=1, windows=t["windows"], minutes_left="14", period="Dec 10 2025 to Aug 31 2026", result=f"{buy(t)}, a minute later {buy(m)}",
                         verdict="Held on windows it never saw. A lead: new windows decide" if L["verdict"].startswith("a lead") else "Lost: long-run delta ends here" if t["range"][1] < 0 else "Not shown either way: long-run delta ends here", **common | dict(status="EXPLORATORY" if L["verdict"].startswith("a lead") else "REJECTED", command="python -m research.lab.r14_last", artifact="results_data/r14_last.json")))
    f = RESULTS / "r15_wait.json"
    if f.exists():
        W = json.loads(f.read_text())
        a, b, gain = W["cautious"], W["hopeful"], next(iter(W["income"].values()))["all"]
        rows.append(dict(experiment_id="R15", what="Kalshi pays members whose orders wait near the best price: 100 contracts on each side of the 14 Bitcoin price markets that pay it (no 15-minute market does)", hypothesis="the reward is more than the bad fills cost", trials=1, windows=None, minutes_left="", period="fills Dec 4 to 31 2026, income from ten minutes on Jan 1 2027",
                         result=f"About ${gain:.1f} a day in, ${-a['dollars_a_day']:.1f} a day lost on fills (${-a['range'][1]:.1f} to ${-a['range'][0]:.1f}), filled more kindly ${-b['dollars_a_day']:.1f}", verdict="Lost: it ends here", **common | dict(command="python -m research.lab.r15_wait", artifact="results_data/r15_wait.json")))
    return rows


def fidelity() -> str:
    f = RESULTS / "replay_fidelity.json"
    if not f.exists():
        return "NOT MEASURED"
    r = json.loads(f.read_text())
    return f"Same side in {100 * r['same_side_public_inputs']:.1f}% of {r['windows']} windows from public data ({100 * r['same_side']:.1f}% with the inputs the bot had saved); right {100 * r['accuracy_public_inputs']:.1f}% against {100 * r['accuracy_saved']:.1f}%"


def plain_rows() -> list[dict]:
    X, A, W = (json.loads((DATA / f).read_text()) for f in ("extra.json", "ablation_older.json", "walk.json"))
    g, sig = X["gate"], {s["signal"]: s for s in A["signals"]}
    S = json.loads((DATA / "search.json").read_text())
    n, best = len(S), min(r["diff_vs_kalshi_x1e4"] for r in S)
    P = json.loads((RESEARCH / "permutation.json").read_text())
    c = g["cents_per_window"]
    t = sig["technical"]
    a = list(csv.DictReader((RESEARCH / "label_audit.csv").open()))[-1]
    R = [
        dict(experiment_id="E00", handoff_id="4.3", what="Is the answer key right? Kalshi's results against its own settlement numbers", hypothesis="the saved results are the official ones", source_refs="P16 P17",
             period="Mar 19 to Dec 29 2026", windows=int(a["windows"]), result=f"{int(a['by_rule_checked']) - int(a['by_rule_differs']):,} of {int(a['by_rule_checked']):,} agree. A plain candle would call {100 * int(a['binance_candle_differs']) / int(a['binance_candle_checked']):.1f}% of the windows wrong",
             verdict="Kalshi's result is the truth here", status="CHECK PASSED", command="python -m research.lab.audit", artifact="label_audit.csv", trials=1),
        dict(experiment_id="E01", handoff_id="4.1", what="Is the replayed old bot the real one?", hypothesis="the replay gives the forecast the running bot saved", source_refs="repo",
             result=fidelity(), verdict="Good enough to compare with", status="CHECK PASSED", period="Dec 17 to 28 2026", command="python -m research.lab.fidelity", artifact="results_data/replay_fidelity.json", trials=1),
        dict(experiment_id="E14", handoff_id="8.2", what=f"{n} random settings of trees and straight models", hypothesis="a better setting exists", source_refs="P09 V01-24 V08", trials=n,
             result=f"Best error {best:+.1f}, accuracy {100 * min(r['acc'] for r in S):.1f} to {100 * max(r['acc'] for r in S):.1f}%", verdict="None beat the average of three", status="REJECTED", command="python -m research.lab.search"),
        dict(experiment_id="E15", handoff_id="8.3", what="Could luck do this? The 17 models of the ladder on inputs moved to the wrong day", hypothesis="our score is not a product of trying many things", source_refs="V08 P12", trials=P["repeats"],
             result=f"{P['as_good']} of {P['repeats']} repeats were as good, chance {100 * P['p']:.1f}%", verdict="No shifted copy was as good. A rough check: it leaves out the 60 random settings, and one of 154 possible shifts", status="EXPLORATORY", command="python -m research.lab.permute"),
        dict(experiment_id="E16", handoff_id="8.1", what="The old bot's 18 signals, one by one", hypothesis="some of its signals hurt it", source_refs="repo V01-31", trials=18, windows=A["n"],
             result=f"Chart indicators right {100 * t['right_when_active']:.0f}% of the time; without them the bot gets {t['without_points']:+.1f} points [{t['without_points_range'][0]:+.1f}, {t['without_points_range'][1]:+.1f}]",
             period="May to Dec 2026", verdict="Momentum works, most others are coin flips", status="EXPLORATORY", command="python -m research.lab.ablation older"),
        dict(experiment_id="E17", handoff_id="RL0 RL2", what="A learning gate that decides when to buy (small reinforcement learner)", hypothesis="it learns when to stay out", source_refs="V05 P13 P14", trials=len(c), windows=g["windows"],
             result=f"{min(c):+.2f} to {max(c):+.2f} cents a window over {len(c)} starts; the fixed rule made {g['fixed_rule_cents_per_window']:+.2f}", verdict="Lost against the fixed rule", status="REJECTED", command="python -m research.lab.extra"),
        dict(experiment_id="E18", handoff_id="12", what="Money after fees, with worse prices, later prices and a 50 cent cap", hypothesis="the better chances pay for the fee", source_refs="P18 P19 P20 V01", result="See execution_stress.csv", period="Sep to Dec 2026",
             verdict="Decided on the unseen windows", status="EXPLORATORY", command="python -m research.lab.reports"),
        dict(experiment_id="E19", handoff_id="C06", what="Learn again every month, or once and never again", hypothesis="an old model goes stale", source_refs="V02 V09-14 P04", result=monthly(), windows=11624, period="May to Aug 2026",
             verdict="Not shown either way", status="EXPLORATORY", command="python -m research.lab.monthly", artifact="results_data/monthly.json"),
        dict(experiment_id="E05b", handoff_id="A02", what="Walls in the order book that stay or refill", hypothesis="a wall that stays says more than a big one", source_refs="P01 P05", result="No saved second by second order book for these months",
             verdict="Not tested", status="BLOCKED: DATA"),
        dict(experiment_id="E06b", handoff_id="A06", what="Depth of Kalshi's own order book", hypothesis="size on Kalshi says where the price goes", source_refs="P02 P18", result="Kalshi gives price history without sizes",
             verdict="Not tested", status="BLOCKED: DATA"),
        dict(experiment_id="E08b", handoff_id="C04", what="Liquidations", hypothesis="forced selling is followed by a move", source_refs="V03P", result="No free history of single liquidations. Open-interest falls lost in an earlier test (Dec 17)",
             verdict="Not tested here", status="BLOCKED: DATA"),
        dict(experiment_id="E13b", handoff_id="model ladder 4", what="DeepLOB, a deep net on the full order book", hypothesis="shapes in the book say the next move", source_refs="P03", result="Needs the full order book of these months",
             verdict="Not tested", status="BLOCKED: DATA"),
    ]
    c10 = W[str(PRIMARY)]
    assert c10["n"] > 10_000
    return [dict(in_list=1) | r for r in R]


def luck() -> dict:
    P = json.loads((DATA / "perm.json").read_text())
    real, null = next(r for r in P if r[0] == 0), [r for r in P if r[0] != 0]
    b = np.array([r[1] for r in null])
    k = int((b <= real[1]).sum())
    c, e = np.histogram(b, bins=np.arange(np.floor(b.min() * 4) / 4, np.ceil(b.max() * 4) / 4 + .26, .25))
    A = np.array([r[3] for r in null])
    return dict(statistic="lowest error (Brier, in ten-thousandths, against Kalshi's price) among the 17 models of the ladder", repeats=len(null), possible=len(null), observed=real[1], best_model=real[2], as_good=k,
                p=(1 + k) / (len(null) + 1), accuracy_points_observed=real[3], accuracy_p=float((1 + (A >= real[3]).sum()) / (len(A) + 1)), histogram=dict(counts=c.tolist(), edges=[round(float(v), 2) for v in e]),
                null_quantiles={str(q): float(np.percentile(b, q)) for q in (0, 2.5, 25, 50, 75, 97.5, 100)},
                note="Inputs other than Kalshi's were moved by whole days, at least 7, against prices and results. 153 such shifts exist, so all of them were used; the protocol asked for 199, which the data can not give. The 60 random settings were not repeated on every shift; on the two shifts where they were, their best was -0.5 and -0.1.")


def fmt(v: object) -> object:
    return f"{v:.4f}" if isinstance(v, float | np.floating) else v


def table(name: str, cols: list[str], rows: list[dict]) -> None:
    with (RESEARCH / name).open("w", newline="") as f:
        w = csv.DictWriter(f, cols, restval="", extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows({k: fmt(v) for k, v in r.items()} for r in rows)


def money_older() -> dict:
    R = {}
    for m in MARKS:
        if m > 1:
            z = dict(np.load(DATA / f"out/walk_{m}.npz"))
            R[m] = holdout.money_table(z["p"], z, data.quotes_later(z), 10_000)
    return R


def ideas(rows: list[dict]) -> list[dict]:
    keep = [r for r in rows if r.get("in_list") and r.get("brier_low_e4") not in (None, "")]
    R = [dict(idea=r["what"].replace("THE NEW FORECAST: the average of E02a, E12a and E12b", "The new forecast"), experiment=r["experiment_id"], source=r["source_refs"], accuracy=r["accuracy"], points=r["points"],
              brier_diff=r["brier_diff_e4"], brier_range=[r["brier_low_e4"], r["brier_high_e4"]], strong=r["experiment_id"] == "E12") for r in keep]
    return sorted(R, key=lambda r: r["brier_diff"])


def digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def limits(r: dict) -> tuple[str, str]:
    """What a row can not tell, and how chance was measured for it."""
    e = r["experiment_id"]
    if r["status"] == "BLOCKED: DATA":
        return "No data, so no result", ""
    if e == "R15":
        return "Income from ten minutes only, a mild end of the cost above it. An order five minutes old, 100 contracts a side a day", "whole days drawn 4,000 times"
    if e.startswith("E14"):
        return "Building period only, one try each, no range of its own", "Not in the luck check: that repeated the 17 models"
    if e in ("E00", "E01"):
        return "A check of the data, not a forecast", ""
    if e == "E15":
        return "Only 153 whole-day shifts exist, and the 60 settings were not repeated", "inputs moved by whole days"
    if e == "E21":
        return "Found after the opening among 30 numbers. Most buys cost more than 50 cents", "whole days drawn 10,000 times"
    if e == "E16":
        return "Replayed bot, 8 of 18 signals have no history. Signals were taken out one by one, its trading strategies were not", "whole days drawn 10,000 times"
    if e == "E17":
        return "Building period only, a small learner with few inputs", "several random starts"
    if e == "E18":
        return "Quoted prices, size on offer not known, one contract", "whole days drawn 10,000 times"
    if e[0] == "R":
        return "Building period only", "whole days drawn 10,000 times"
    if e[0] == "S":
        return "Building period only, on Binance's prices. Quoted prices, size on offer not known. The old strategy was replayed on one window in eight", "whole days drawn 10,000 times"
    base = "Binance stands in for the settlement index. "
    return base + ("Unseen months are used up" if r["status"] == "OOS TESTED" else "Building period only"), "whole days drawn 10,000 times" + ("" if e == "E13" or r.get("trials") != 1 else "; part of the luck check E15" if e not in ("E03a", "E09a", "E09b", "E20", "E12") else "")


def prediction_files() -> str:
    """What each file of forecasts holds, with its hash, so that a copy can be checked."""
    F = [("baseline_window_predictions.csv.gz", "the replayed old bot, one row per window, 10 minutes left"), ("candidate_window_predictions.csv.gz", "the new forecast, six rows per window: 12, 10, 7, 5, 3 and 1 minutes left"),
         ("paired_window_results.csv.gz", "both on the same windows, 10 minutes left, building period and unseen"), ("results_data/paired_windows.csv.gz", "the 3,963 unseen windows of the main result, written by the opening itself")]
    L = ["# The files of forecasts", "", "Made by `python -m research.lab.records`. A hash is the SHA-256 of the file as it lies here.", "", "| File | What | Rows | Hash |", "|---|---|---|---|"]
    for f, what in F:
        with gzip.open(RESEARCH / f, "rt") as g:
            n = sum(1 for _ in g) - 1
        L.append(f"| `{f}` | {what} | {n:,} | `{digest(RESEARCH / f)}` |")
    L += ["", "| Column | What it is |", "|---|---|", "| `period` | `older` = building period, each month by a model that knew only earlier ones; `unseen` = Sep to Dec 2026, opened once |", "| `ticker` | Kalshi's own name of the window |",
          "| `decision_ts` | the second the forecast was made for, UTC. Only data up to it was used |", "| `minutes_left`, `mark_minutes_left` | minutes until the window ends |", "| `p_yes_new`, `p_yes_old_bot` | the chance of YES each one named, 0 to 1. At 0.5 or more it counts as YES |",
          "| `p_yes_own_signals_only` | the old bot before it is pulled to Kalshi's price |", "| `kalshi_mid`, `yes_bid`, `yes_ask` | Kalshi's quote at that second, in dollars; mid is the middle |", "| `settled_yes` | 1 when Kalshi settled YES |",
          "| `old_right`, `new_right` | 1 when the named side won |", "", "The settlement rule and the locked inputs are in `baseline_manifest.json`. The bot's own saved forecasts are private and are not here: only their totals are, in `holdout_report.md`.", ""]
    return "\n".join(L)


def main() -> None:
    (RESEARCH / "permutation.json").write_text(json.dumps(luck(), indent=1) + "\n")
    L, z, D = ladder_rows()
    rows = L + other_rows(z, D)
    for r in rows:
        r["result"] = words(r)
        r["verdict"], r["status"] = judge(r) if r["experiment_id"] != "E12" else ("Chosen and locked before the unseen windows", "EXPLORATORY")
    rows += plain_rows() + lead_row() + search_rows() + round_two_rows() + strategy_rows() + taught_row() + market_rows() + offer_row() + filter_rows() + flip_rows() + delta_rows()
    late = after_opening()
    for r in rows:
        if r["experiment_id"] in late:
            x = late[r["experiment_id"]]
            r["result"] = x.pop("more") if r["experiment_id"] == "E18" else r["result"] + ". " + x.pop("more")
            r |= x
    man = json.loads((RESEARCH / "baseline_manifest.json").read_text())
    for r in rows:
        r.setdefault("period", OLDER if r["status"] != "BLOCKED: DATA" else "")
        r.setdefault("minutes_left", PRIMARY if r["status"] != "BLOCKED: DATA" else "")
        r.setdefault("baseline", "Kalshi's price" if "brier" in r else "")
        m = RESEARCH / "lab" / (r["command"].split("research.lab.")[1].split()[0] + ".py") if r.get("command") else None
        r["limitations"], r["null_method"] = limits(r)
        r["code_hash"] = digest(m)[:12] if m else ""
        r["data_hash"] = man["data"]["out/feat_10.npz"][:12] if m else ""
        if r.get("artifact") in COPIES:
            r["artifact"] = "results_data/" + r["artifact"]
    rows.sort(key=lambda r: r["experiment_id"])
    table("experiment_registry.csv", COLS, rows)
    (DATA / "ideas.json").write_text(json.dumps(ideas(rows)))
    (DATA / "money_older.json").write_text(json.dumps(money_older()))
    for f in COPIES:
        shutil.copyfile(DATA / f, RESULTS / f)
    (RESEARCH / "prediction_files.md").write_text(prediction_files())
    print(len(rows), "tests;", sum(bool(r.get("in_list")) for r in rows), "on the page")
    for r in rows:
        if r.get("in_list"):
            print(r["experiment_id"], "|", r["what"][:60], "|", r["result"], "|", r["verdict"], "|", r["status"])


if __name__ == "__main__":
    main()
