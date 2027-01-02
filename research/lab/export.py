"""Turns result files into the data the Research Results page reads. Nothing is computed by hand and nothing is made up:
a part without a result file is written as null and the page says NOT MEASURED. python -m research.lab.export OUTDIR"""

from __future__ import annotations

import csv
import datetime as dt
import json
import math
import sqlite3
import sys
from functools import cache
from pathlib import Path

import numpy as np

from . import data, holdout, models
from . import incumbent as inc
from .freeze import load_model
from .labels import MONEY, label
from .paths import DATA, MARKS, PRIMARY, RESEARCH, SPLIT
from .saved import saved_forecasts

S0 = 1773532800
STEP = 20
WEEK = 604_800  # details lie in files of seven days, named after their first day
LOG_FROM, LOG_TO = 1797465600, 1798502400  # Dec 17 to 28 2026, the days the bot saved its own forecasts
WORDS = {
    "k_spread": "Kalshi's spread", "k_hi": "Kalshi's high in the last minute", "k_lo": "Kalshi's low in the last minute",
    "k_vol": "Kalshi's volume", "k_volratio": "a jump in Kalshi's volume", "dist_bp": "distance from the line", "fv_gap": "fair value against Kalshi",
    "lvol": "how much the price moves", "vr_5_60": "5 minutes wilder than the hour", "vr_1_15": "the last minute wilder than before",
    "vr_60_240": "the hour wilder than the last four", "volsurp60": "a jump in trading", "ntr60": "number of trades", "rngpos": "place in the hour's range",
    "twap_gap": "distance from the 5-minute average", "basis_mom5": "futures ahead of spot", "prem_bp": "futures premium", "dprem_bp": "change in futures premium",
    "fund_bp": "funding rate", "doi15": "new futures positions, 15 minutes", "doi60": "new futures positions, 1 hour", "lsr": "long and short accounts",
    "oi_x_ret": "new positions with the move", "depth_imb": "futures book, bids against asks", "ddepth5": "change in the futures book", "h_sin": "hour of day",
    "h_cos": "hour of day", "weekend": "weekend", "prev1": "the window before", "prev2": "two windows before", "prev3": "three windows before",
    "streak": "same side in a row", "k_logit": "Kalshi's price", "fv": "distance, time and wildness",
}
OLD = {
    "momentum": "momentum", "technical": "chart indicators", "orderflow": "Kalshi order flow", "mean_reversion": "snap back", "cross_exchange": "Kraken gap",
    "taker_flow": "big takers", "settlement_bias": "last results", "cross_asset": "Ethereum market", "chainlink": "Chainlink gap", "btc_beta": "Bitcoin beta",
    "hour_signal": "hour of day", "funding_rate": "funding rate", "predicted_funding": "predicted funding", "liquidation": "liquidations",
    "funding_divergence": "funding gap", "liquidation_ratio": "liquidation ratio", "path_efficiency": "straight or choppy path", "time_decay": "time decay",
}


def word(n: str) -> str:
    if n in WORDS:
        return WORDS[n]
    if n.startswith("k_dlogit"):
        return f"Kalshi's move, last {n[-1]} min"
    if n[0] == "z":
        return "distance from the line"
    if n[0] == "r" and n[1:].isdigit():
        s = int(n[1:])
        return f"price move, last {s} s" if s < 60 else f"price move, last {s // 60} min"
    for a, b in (("tk", "buyers against sellers"), ("ofz", "buying pressure"), ("pe", "straight or choppy path"), ("absorb", "buying that did not move the price")):
        if n.startswith(a):
            s = int("".join(c for c in n if c.isdigit()))
            return f"{b}, {s} s" if s < 60 else f"{b}, {s // 60} min"
    if n.startswith("fut_"):
        return f"{n.split('_')[1]} futures buyers"
    return n.split("_")[0] + " ahead of Bitcoin"


@cache
def seconds() -> np.ndarray:
    return np.load(DATA / "out/s_c.npy", mmap_mode="r")


@cache
def market() -> dict:
    with sqlite3.connect(DATA / "raw/k.db") as q:
        return {t: (o, c, s, e, r) for t, o, c, s, e, r in q.execute("select ticker, open_ts, close_ts, strike, exp, result from m")}


def ints(a: np.ndarray, k: int = 10_000) -> list:
    """Whole ten-thousandths. A chance just under one half must not be rounded up to one half: that would change its side."""
    return [None if not np.isfinite(v) else k // 2 - 1 if v < 0.5 and round(v * k) >= k // 2 else int(round(v * k)) for v in np.asarray(a, float)]


def whole(v: float) -> str:
    """Whole percent the way the page rounds: 4.5 becomes 5, not 4. Close to one half with a decimal, so that 50.3% does not read as 50%."""
    if 0.485 < v < 0.515 and v != 0.5:
        return f"{math.floor(round(1000 * v, 6) + 0.5) / 10:.1f}%"
    return f"{math.floor(round(100 * v, 6) + 0.5)}%"


def fine(a: np.ndarray) -> list:
    """The same with two decimals. The money rule buys on a hair: four decimals changed 3 of 216 buys."""
    return [None if not np.isfinite(v) else min(round(v * 10_000, 2), 4999.99) if v < 0.5 else round(v * 10_000, 2) for v in np.asarray(a, float)]


def scope(name: str) -> dict | None:
    """One period as columns. o = old bot, op = its own signals said something, n = new forecast, k = Kalshi's mid, b and a = best YES bid and ask, all in ten-thousandths, o and n with two more decimals."""
    kind = "walk" if name == "older" else "unseen"
    if not (DATA / f"out/{kind}_{PRIMARY}.npz").exists():
        return None
    Z = {m: dict(np.load(DATA / f"out/{kind}_{m}.npz")) for m in MARKS}
    saved = saved_forecasts() if name == "log" else None
    ticks = [str(t) for t in Z[PRIMARY]["tick"]]
    if saved:
        ticks = [t for t in ticks if any(t in saved[m] for m in MARKS)]
    y = {str(t): int(v) for t, v in zip(Z[PRIMARY]["tick"], Z[PRIMARY]["y"], strict=True)}
    M = market()
    R = dict(open=[M[t][0] for t in ticks], y=[y[t] for t in ticks], marks={})
    old = np.load(DATA / "out/old10.npz")
    po = {str(t): float(v) for t, v in zip(old["tick"], old["p"], strict=True)}
    own = {str(t): int(v != 0.5) for t, v in zip(old["tick"], old["raw"], strict=True)}
    for m in MARKS:
        i = {str(t): k for k, t in enumerate(Z[m]["tick"])}
        g = lambda c: np.array([Z[m][c][i[t]] if t in i else np.nan for t in ticks])  # noqa: B023, E731
        o = ([saved[m][t][0] if t in saved[m] else np.nan for t in ticks] if saved else
             [po.get(t, np.nan) for t in ticks] if m == PRIMARY else None)
        op = ([int(saved[m][t][0] != 0.5) if t in saved[m] else None for t in ticks] if saved else [own.get(t) for t in ticks] if m == PRIMARY else None)
        R["marks"][m] = dict(op=op, n=fine(g("p")), k=ints(g("mid")), b=ints(g("bid")), a=ints(g("ask")), o=fine(np.array(o)) if o is not None else None)
    d = data.load(PRIMARY, "older" if name == "older" else "unseen")
    at = {str(t): k for k, t in enumerate(d["tick"])}
    G = holdout.groups(d, holdout.cuts(data.load(PRIMARY)))
    j = np.array([at[t] for t in ticks], int)
    R["groups"] = {k: dict(names=list(v), of=[int(x) for x in np.select([m[j] for m in v.values()], range(len(v)), -1)]) for k, v in G.items() if k != "Month"}
    R["ticks"] = ticks
    return R


def money(v: float) -> str:
    return f"${abs(v):,.0f}" if abs(v) >= 10 else f"${abs(v):.2f}"


def details(tick: str, x: np.ndarray, names: list[str], z: dict, i: int, ridge: dict, old: dict | None, M: dict) -> dict:
    o, c, strike, final, res = M[tick]
    C, a = seconds(), o - S0
    ref = float(C[a - 60: a].mean())
    path = [round(float(C[a + s - 1]) - ref, 1) for s in range(0, 901, STEP)]
    T = o + 900 - 60 * PRIMARY
    now = float(C[T - S0 - 1]) - ref
    v = (np.clip((x[[names.index(n) for n in ridge["cols"]]] - np.array(ridge["mean"])) / np.array(ridge["scale"]), -5, 5)) * np.array(ridge["coef"])
    push: dict[str, float] = {}
    for n, s in zip(ridge["cols"], v, strict=True):
        if n not in ("k_logit", "fv", "fv_gap", "z", "z300", "z900", "z3600", "dist_bp"):
            push[word(n)] = push.get(word(n), 0) + float(s)
    top = sorted(push.items(), key=lambda t: -abs(t[1]))[:4]
    y, p, mid = int(z["y"][i]), float(z["p"][i]), float(z["mid"][i])
    fv = float(models.sigmoid(x[names.index("fv")]))
    R = dict(t=tick, line=strike, final=final, moved=round(final - strike, 2) if final and strike else None, path=path, now=round(now, 1),
             fv=round(fv, 3), parts=[round(float(q), 3) for q in z["parts"][:, i]] if "parts" in z else None, push=[[n, round(s, 3)] for n, s in top])
    end = "YES" if y else "NO"
    on = "above" if now >= 0 else "below"
    say = [f"With 10 minutes left Bitcoin was {money(now)} {on} the line and Kalshi put YES at {whole(mid)}."]
    crossed = (now >= 0) != (y == 1)
    if old:
        s = sorted(zip(inc.SIG, old["s"] * inc.W, strict=True), key=lambda t: -abs(t[1]))[:4]
        R["old"] = dict(p=round(old["p"], 3), own=round(old["own"], 3), top=[[OLD[n], round(float(w), 3)] for n, w in s if abs(w) > 1e-4], back=round(old["back"] / 60, 1))
        lean = OLD[s[0][0]]
        if old["raw"] == 0.5:  # the same rule as the money table: its own signals said nothing
            R["old"]["top"] = []
        if round(old["p"], 4) == 0.5:
            text = "The old bot had no opinion. It said exactly 50%, which counts as YES."
        elif old["raw"] == 0.5:
            text = f"The old bot had no opinion of its own at that moment. It ended at {whole(old['p'])}."
        else:
            weak = " only a little" if abs(old["own"] - 0.5) < 0.05 else ""
            text = f"The old bot leaned{weak} towards {'YES' if old['own'] > 0.5 else 'NO'}, mostly on {lean}, and ended at {whole(old['p'])}."
        R["old"]["say"] = text
    say.append(f"The new forecast said {whole(p)}" + (f", about {abs(100 * (p - mid)):.0f} points {'above' if p > mid else 'below'} Kalshi's price." if abs(p - mid) >= 0.015 else ", about the same as Kalshi's price."))
    m = "" if not (final and strike) else f" by {money(final - strike)}"
    say.append(f"It settled {end}{m}." + (" The price crossed the line after the forecast." if crossed else ""))
    R["say"] = say

    def cause(q: float, is_old: bool) -> str:
        if (q >= 0.5) == (y == 1):
            return ""
        if is_old and round(q, 4) == 0.5:
            return "No opinion, counted as YES"
        if is_old and old["raw"] != 0.5 and (old["own"] >= 0.5) == (q >= 0.5) and (q >= 0.5) != (now >= 0):
            return "Old signals went against the price"
        if 0.45 <= q <= 0.55:
            return "Too close to call"
        return "Price crossed the line later" if crossed else "Went against the price"
    R["why_new"] = cause(p, False)
    if old:
        R["why_old"] = cause(old["p"], True)
    return R


def weeks(name: str, by: dict[str, dict]) -> dict:
    """Adds every window's details to `by`, one entry per seven days. The week of the split holds windows of both periods."""
    kind = "walk" if name == "older" else "unseen"
    z = dict(np.load(DATA / f"out/{kind}_{PRIMARY}.npz"))
    d = data.load(PRIMARY, "older" if name == "older" else "unseen")
    at = {str(t): k for k, t in enumerate(d["tick"])}
    old = np.load(DATA / "out/old10.npz")
    H, oi = old["hist"], {str(t): k for k, t in enumerate(old["tick"])}
    ridge = load_model(PRIMARY)["parts"][0]
    M, K = market(), {}
    with sqlite3.connect(DATA / "raw/k.db") as q:
        for i, t in enumerate(map(str, z["tick"])):
            j = oi.get(t)
            o = None if j is None else dict(p=float(old["p"][j]), own=float(old["own"][j]), raw=float(old["raw"][j]), s=H[j, -1, :18].astype(float), back=float(old["back3600"][j]))
            r = details(t, d["X"][at[t]], d["names"], z, i, ridge, o, M)
            rows = {e: (b, a) for e, b, a in q.execute("select end_ts, bc, ac from k where ticker=?", (t,))}
            op = M[t][0]
            r["k"] = [None if e not in rows or None in rows[e] else round((rows[e][0] + rows[e][1]) / 2, 3) for e in range(op + 60, op + 901, 60)]
            by.setdefault(dt.datetime.fromtimestamp(op // WEEK * WEEK, dt.UTC).strftime("%Y-%m-%d"), {})[t] = r
            K[t] = (r.get("why_old"), r["why_new"])
    return K


def read(p: Path) -> object:
    return json.loads(p.read_text()) if p.exists() else None


def sources() -> list[dict]:
    f = RESEARCH / "source_registry.csv"
    if not f.exists():
        return []
    keep = ("source_id", "title", "creator", "canonical_url", "transcript_status", "evidence_level", "original_claim", "experiment_ids", "adopted_or_rejected", "reason")
    return [{k: r.get(k, "") for k in keep} for r in csv.DictReader(f.open())]


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    S = dict(built=dt.datetime.now(dt.UTC).isoformat(timespec="seconds"), split=SPLIT, holdout=read(holdout.OUT), extra=read(DATA / "extra.json"),
             ablation={k: read(DATA / f"ablation_{k}.json") for k in ("older", "unseen", "log")}, luck=read(RESEARCH / "permutation.json"),
             registry=[{k: r[k] for k in ("experiment_id", "what", "result", "verdict", "status", "in_list")} | dict(label=label(r), money=MONEY.get(r["experiment_id"])) for r in csv.DictReader((RESEARCH / "experiment_registry.csv").open())] if (RESEARCH / "experiment_registry.csv").exists() else [],
             ideas=read(DATA / "ideas.json"), money_older=read(DATA / "money_older.json"), fidelity=read(RESEARCH / "results_data/replay_fidelity.json"),
             labels=list(csv.DictReader((RESEARCH / "label_audit.csv").open()))[-1] if (RESEARCH / "label_audit.csv").exists() else None,
             shadow=read(RESEARCH / "results_data/shadow.json"), followup=read(RESEARCH / "results_data/followup.json"), lead=read(RESEARCH / "results_data/lead.json"), manifest=read(RESEARCH / "baseline_manifest.json"), sources=sources(), scopes=[])
    by: dict[str, dict] = {}
    for n in ("unseen", "log", "older"):
        r = scope(n)
        if r is None:
            continue
        if n != "log":
            w = weeks(n, by)
            r["why"] = [list(w.get(t, (None, ""))) for t in r["ticks"]]
        (out / f"{n}.json").write_text(json.dumps(r, separators=(",", ":")))
        S["scopes"].append(n)
        print(n, len(r["open"]), "windows", flush=True)
    (out / "week").mkdir(exist_ok=True)
    for k, v in by.items():
        (out / "week" / f"{k}.json").write_text(json.dumps(v, separators=(",", ":")))
    (out / "summary.json").write_text(json.dumps(S, separators=(",", ":"), default=lambda v: None if isinstance(v, float) and math.isnan(v) else v))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
