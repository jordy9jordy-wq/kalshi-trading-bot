"""Checks the answer key and the data. Writes research/label_audit.csv (by month), research/results_data/label_audit_windows.csv.gz (one line
per window) and data_quality.json. python -m research.lab.audit"""

from __future__ import annotations

import csv
import datetime as dt
import gzip
import io
import json
import sqlite3

import numpy as np

from . import data
from .paths import DATA, MARKS, PRIMARY, RESEARCH, RESULTS, SPLIT


def yes(final: float, strike: float) -> bool:
    """Kalshi's rule for KXBTC15M: YES when the average before the close is at or above the average before the open."""
    return final >= strike


def windows() -> list[dict]:
    with sqlite3.connect(DATA / "raw/k.db") as q:
        return [dict(ticker=t, open=o, close=c, strike=s, final=e, result=r) for t, o, c, s, e, r in q.execute("select ticker, open_ts, close_ts, strike, exp, result from m order by close_ts")]


def index_averages(offset: int) -> dict[int, tuple[float, int]]:
    """Own recording of the settlement index: average of the 60 readings that end `offset` seconds before each quarter hour."""
    f = DATA / "ex/rec_brti.csv.gz"
    if not f.exists():
        return {}
    v = {}
    for r in csv.DictReader(gzip.open(f, "rt")):
        v[int(float(r["ts_index"]))] = float(r["value"])
    out = {}
    for q in range(min(v) // 900 * 900, max(v) + 901, 900):
        s = [v[k] for k in range(q - 59 - offset, q + 1 - offset) if k in v]
        if s:
            out[q] = (float(np.mean(s)), len(s))
    return out


def spot() -> tuple[np.ndarray, int]:
    return np.load(DATA / "out/s_c.npy", mmap_mode="r"), int(np.load(DATA / "out/s_t0.npy")[0])


def main() -> None:
    W = windows()
    by = {w["open"]: w for w in W}
    C, S0 = spot()
    best = {}
    for off in (0, 1):
        a = index_averages(off)
        d = [abs(a[w["close"]][0] - w["final"]) for w in W if w["final"] and a.get(w["close"], (0, 0))[1] == 60]
        best[off] = (float(np.median(d)), float(np.mean(np.array(d) < 0.011)), len(d)) if d else (9e9, 0, 0)
    off = min(best, key=lambda k: best[k][0])
    brti = index_averages(off)
    rows = []
    for w in W:
        r = dict(ticker=w["ticker"], close_ts=w["close"], strike=w["strike"], final=w["final"], official=w["result"])
        full = w["strike"] is not None and w["final"] is not None
        r["by_rule"] = ("yes" if yes(w["final"], w["strike"]) else "no") if full else ""
        p = by.get(w["close"])
        r["next_line_is_this_final"] = "" if p is None or p["strike"] is None or w["final"] is None else int(abs(p["strike"] - w["final"]) < 0.011)
        i, j = w["open"] - S0, w["close"] - S0
        if i >= 60 and j <= len(C):
            r["binance_average"] = "yes" if C[j - 60: j].mean() >= C[i - 60: i].mean() else "no"
            r["binance_candle"] = "yes" if C[j - 1] >= C[i - 1] else "no"
        a, b = brti.get(w["open"], (0, 0)), brti.get(w["close"], (0, 0))
        if a[1] == b[1] == 60:
            r["own_index_recording"] = "yes" if yes(round(b[0], 2), round(a[0], 2)) else "no"
        r["margin"] = round(w["final"] - w["strike"], 2) if full else ""
        rows.append(r)
    M: dict[str, list[dict]] = {}
    for r in rows:
        M.setdefault(dt.datetime.fromtimestamp(r["close_ts"] - 1, dt.UTC).strftime("%Y-%m"), []).append(r)
    kinds = ("by_rule", "own_index_recording", "binance_average", "binance_candle")
    out = []
    for m, q in [*sorted(M.items()), ("all", rows), ("used here (Mar 19 to Dec 29)", [r for r in rows if r["close_ts"] > 1773878400])]:
        o = dict(month=m, windows=len(q), yes=sum(r["official"] == "yes" for r in q), no_final_value=sum(r["final"] is None for r in q), exact_ties=sum(r["margin"] == 0 for r in q),
                 line_differs_from_last_final=sum(r["next_line_is_this_final"] == 0 for r in q))
        for k in kinds:
            h = [r for r in q if r.get(k)]
            o[k + "_checked"], o[k + "_differs"] = len(h), sum(r[k] != r["official"] for r in h)
        out.append(o)
    with (RESEARCH / "label_audit.csv").open("w", newline="") as f:
        c = csv.DictWriter(f, list(out[0]), lineterminator="\n")
        c.writeheader()
        c.writerows(out)
    s = io.StringIO()
    c = csv.DictWriter(s, ["ticker", "close_ts", "strike", "final", "margin", "official", *kinds, "next_line_is_this_final"], restval="", lineterminator="\n")
    c.writeheader()
    c.writerows(rows)
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "label_audit_windows.csv.gz").write_bytes(gzip.compress(s.getvalue().encode(), 9, mtime=0))
    print(json.dumps(out[-1], indent=1))
    bad = [r for r in rows if r["by_rule"] and r["by_rule"] != r["official"]]
    print("rule differs:", bad[:10])
    print("index offset", off, best)
    Q = dict(index_recording=dict(seconds_offset=off, median_gap_dollars=best[off][0], within_a_cent=best[off][1], windows=best[off][2]), marks={}, seconds={})
    n, miss = np.load(DATA / "out/s_n.npy", mmap_mode="r"), np.load(DATA / "out/s_miss.npy", mmap_mode="r")
    for k in range(len(n) // 86400):
        a = slice(k * 86400, (k + 1) * 86400)
        if miss[a].any():
            Q["seconds"][dt.datetime.fromtimestamp(S0 + k * 86400, dt.UTC).strftime("%Y-%m-%d")] = int(miss[a].sum())
    want = {part: [w for w in W if (w["close"] <= SPLIT) == (part == "older") and w["close"] > 1773878400] for part in ("older", "unseen")}
    for part in ("older", "unseen"):
        for mk in MARKS:
            d = data.load(mk, part)
            Q["marks"][f"{part}_{mk}"] = dict(windows=len(want[part]), usable=len(d["T"]), share=len(d["T"]) / len(want[part]), wide_or_missing_quote=len(want[part]) - len(d["T"]),
                                              one_cent_spread=float(np.mean(d["ask"] - d["bid"] < 0.0101)))
    assert Q["marks"][f"older_{PRIMARY}"]["usable"] > 0
    (RESULTS / "data_quality.json").write_text(json.dumps(Q, indent=1) + "\n")
    print(json.dumps({k: v for k, v in Q.items() if k != "seconds"}, indent=None)[:2500], "\nseconds missing by day", Q["seconds"])


if __name__ == "__main__":
    main()
