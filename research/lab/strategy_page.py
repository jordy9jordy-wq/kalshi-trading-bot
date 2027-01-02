"""The numbers of the page's strategy parts, from result files only: python -m research.lab.strategy_page OUTDIR"""

from __future__ import annotations

import csv
import datetime as dt
import json
import re
import sys
from pathlib import Path

import numpy as np

from . import count_two, live, money
from .paths import RESEARCH
from .records import round_two_idea

KEEP = ("windows", "trades", "won", "needed", "paid", "cents_per_trade", "cents_per_trade_range", "cents_per_window", "total_dollars", "worst_fall_dollars")


def few(s: dict) -> dict:
    return {k: s[k] for k in KEEP if k in s}


def build() -> dict:
    kind = "taught_walk" if json.loads((RESEARCH.parent / "config/strategy_two_forecast.json").read_text())["name"].endswith("Coinbase") else "live"
    y = (RESEARCH.parent / "config/settings.strategy2.yaml").read_text()
    said = lambda k: re.search(rf"^\s*{k}:\s*(\S+)", y, re.M)  # noqa: E731
    now = dict(cap=float(said("max_entry_price")[1]), contracts=int(said("value_hold_contracts")[1]), wait=float(said("value_hold_wait_seconds")[1]), favorite=bool(said("value_hold_favorite_only") and said("value_hold_favorite_only")[1] == "true"))  # as the bot is set
    cap, favorite = now["cap"], now["favorite"]
    A = live.against_old(kind, cap, favorite)
    R = dict(prices="Coinbase" if kind == "taught_walk" else "Binance", rule=few(A["strategy_two"]), late=A["late"], same={k: few(A["same_windows"][k]) for k in ("old", "two")} | dict(windows=A["same_windows"]["windows"], better=A["same_windows"]["cents_a_window_better"], never=A["same_windows"]["never_buying_better"]), caps=[], curve={}, pair={})
    for c in (0.60, 0.70, 0.80, 0.90, None) if favorite else (0.50, 0.60, 0.70, 0.80, None):
        r = live.rule(c, kind, favorite)
        R["caps"].append(dict(cap=c, **few(money.summary(r["trades"], r["T"]))))
    for name, how in (("rule", (cap, kind, favorite)), ("first", (0.50, kind, False))):  # the rule as it is set, and the first version
        r = live.rule(*how)
        ok = r["trades"]["ok"]
        o = np.argsort(r["T"][ok])
        R["curve"][name] = dict(t=(r["T"][ok][o]).astype(int).tolist(), net=np.round(r["trades"]["net"][ok][o], 4).tolist(), cents=100 * float(r["trades"]["net"][ok].mean()))
    C = A["curves"]
    o = np.argsort(C["T"])
    R["dollar"] = A["for_each_dollar_bet"]
    R["pair"] = {k: np.round(np.array(C[k])[o], 4).tolist() for k in ("old", "two")} | dict(t=np.array(C["T"], int)[o].tolist())
    R["count"] = None
    if count_two.LOCK.exists():
        L = list(csv.DictReader(count_two.ROWS.open())) if count_two.ROWS.exists() else []
        R["count"] = dict(since=json.loads(count_two.LOCK.read_text())["locked_at"], windows=len(L), buys=[int(count_two.bets(L, *how)["ok"].sum()) if L else 0 for _, *how in count_two.RULES], first=count_two.FIRST_LOOK, judged=count_two.JUDGED)
    f = RESEARCH / "results_data/round_two.json"
    R["round_two"] = {k: dict(what=round_two_idea(k)[0], note=v["note"], windows=v["windows_scored"], **{c: v["full_against_blend1"][c] for c in ("error_e4", "error_range_95", "points", "points_range_95")}) for k, v in json.loads(f.read_text()).items()} if f.exists() else {}
    f = RESEARCH / "results_data/r10_market.json"
    R["market"] = json.loads(f.read_text()) if f.exists() else None  # with the market or against it
    f = RESEARCH / "results_data/r10_checks.json"
    R["checks"] = json.loads(f.read_text()) if f.exists() else None  # what the checkers found about it
    f = RESEARCH / "results_data/r11_break_even.json"
    R["even"] = json.loads(f.read_text()) if f.exists() else None  # right up to break-even
    f = RESEARCH / "results_data/r10_late.json"
    R["late_price"] = {k: {c: v[c] for c in ("at once", "a minute later")} | dict(gone=[v[f"closed in a minute, {m} left"] for m in (10, 7)]) for k, v in json.loads(f.read_text()).items()} if f.exists() else None  # was Kalshi slow?
    f = RESEARCH / "results_data/r13_flip.json"
    R["flips"] = flips(json.loads(f.read_text())) if f.exists() else None  # does it help when the lead keeps changing?
    R["delta"] = long_delta()
    R["votes"] = votes(R["round_two"])
    R["now"] = now
    R["built"] = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    return R


def flips(r13: dict) -> dict:
    """R13: the lead changes of a window as an input of the forecast, as a filter for the buys, and as a reason for a third look."""
    few, B = lambda v: {k: v[k] for k in ("buys", "cents", "range")}, r13["R13b filter"]["choppy"]  # noqa: E731
    a = r13["R13a forecast"]
    return dict(advice=a["both together, plain"], windows=a["10"]["windows"], choppy=few(B["yes"]), calm=few(B["no"]), difference=B["difference"], third={m: few(v["choppy"]["yes"]) for m, v in r13["R13c third look"].items()})


def long_delta() -> dict | None:
    """R14: buying minus selling, added up over 4 hours to 30 days: as a filter for the buys, and as a reason to buy at the open."""
    f, g, z = (RESEARCH / f"results_data/r14_{x}.json" for x in ("delta", "open", "last"))
    if not (f.exists() and g.exists() and z.exists()):
        return None
    few = lambda v: {k: v[k] for k in ("buys", "cents", "range")}  # noqa: E731
    R, O, L = (json.loads(x.read_text()) for x in (f, g, z))
    a, c = R["R14a direction"]["judge"], R["R14c strategy two"]["with or against the model's number"]
    return dict(right=a["right"], range=a["range"], windows=a["windows"], with_it=few(c["yes"]), against=few(c["no"]), difference=c["difference"], first=few(O["R14e 2, strongest tenth, buy the number's side"]), winter=few(L["Bitcoin, Dec 10 to Mar 18"]["judge"]), new=few(L["ALL TOGETHER"]), late=few(L["ALL TOGETHER, a minute later"]), lead=L["verdict"].startswith("a lead"))


def votes(tried: dict) -> dict | None:
    """The old strategies as advice for the forecast (R8), and as a filter for the buys (R9)."""
    f, names = RESEARCH / "results_data/r9_filter.json", {"R8A": "Your lab's chart strategies", "R8B": "Your 40 candle setups", "R8C": "The setups from your books"}
    if not f.exists() or not all(k in tried for k in names):
        return None
    r9 = json.loads(f.read_text())
    keys = {"chart strategies": names["R8A"], "candle setups": names["R8B"], "book setups": names["R8C"]}
    rows = lambda b: [dict(name=next(t for k, t in keys.items() if n.startswith(k)), skip="skip" in n, kept=c["kept"]["cents"], kept_buys=c["kept"]["buys"], skipped=c["skipped"]["cents"], skipped_buys=c["skipped"]["buys"], more=c["difference"], range=c["range"]) for n, c in r9[b]["filters"].items() if "range" in c]  # noqa: E731
    return dict(windows=tried["R8A"]["windows"], advice=[dict(name=t, error=tried[k]["error_e4"], range=tried[k]["error_range_95"], points=tried[k]["points"]) for k, t in names.items()], filter={b: rows(b) for b in r9}, winter=json.loads((RESEARCH / "results_data/r9b_winter.json").read_text())["skip when against"])


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    (out / "strategy.json").write_text(json.dumps(build(), separators=(",", ":")))
    print((out / "strategy.json").stat().st_size, "bytes")
