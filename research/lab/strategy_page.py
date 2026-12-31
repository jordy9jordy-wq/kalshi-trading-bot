"""The numbers of the page's Strategy tab, from result files only: python -m research.lab.strategy_page OUTDIR"""

from __future__ import annotations

import csv
import datetime as dt
import json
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
    A = live.against_old(kind)
    R = dict(prices="Coinbase" if kind == "taught_walk" else "Binance", rule=few(A["strategy_two"]), late=A["late"], same={k: few(A["same_windows"][k]) for k in ("old", "two")} | dict(windows=A["same_windows"]["windows"], better=A["same_windows"]["cents_a_window_better"], never=A["same_windows"]["never_buying_better"]), caps=[], curve={}, pair={})
    for cap in (0.50, 0.60, 0.70, 0.80, None):
        r = live.rule(cap, kind)
        R["caps"].append(dict(cap=cap, **few(money.summary(r["trades"], r["T"]))))
        if cap in (0.50, 0.80):
            ok = r["trades"]["ok"]
            o = np.argsort(r["T"][ok])
            R["curve"][str(round(100 * cap))] = dict(t=(r["T"][ok][o]).astype(int).tolist(), net=np.round(r["trades"]["net"][ok][o], 4).tolist())
    C = A["curves"]
    o = np.argsort(C["T"])
    R["dollar"] = A["for_each_dollar_bet"]
    R["pair"] = {k: np.round(np.array(C[k])[o], 4).tolist() for k in ("old", "two")} | dict(t=np.array(C["T"], int)[o].tolist())
    R["count"] = None
    if count_two.LOCK.exists():
        L = list(csv.DictReader(count_two.ROWS.open())) if count_two.ROWS.exists() else []
        R["count"] = dict(since=json.loads(count_two.LOCK.read_text())["locked_at"], windows=len(L), buys={str(round(100 * c)): int(count_two.bets(L, c)["ok"].sum()) if L else 0 for c in (0.50, 0.80)}, first=count_two.FIRST_LOOK, judged=count_two.JUDGED)
    f = RESEARCH / "results_data/round_two.json"
    R["round_two"] = {k: dict(what=round_two_idea(k)[0], note=v["note"], windows=v["windows_scored"], **{c: v["full_against_blend1"][c] for c in ("error_e4", "error_range_95", "points", "points_range_95")}) for k, v in json.loads(f.read_text()).items()} if f.exists() else {}
    R["built"] = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    return R


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    (out / "strategy.json").write_text(json.dumps(build(), separators=(",", ":")))
    print((out / "strategy.json").stat().st_size, "bytes")
