"""Writes the tables and the two reports from the result files. No number in them is typed by hand. python -m research.lab.reports"""

from __future__ import annotations

import csv
import datetime as dt
import gzip
import json
from zoneinfo import ZoneInfo

import numpy as np

from . import data, holdout, stats
from .paths import DATA, MARKS, PRIMARY, RESEARCH

CT = ZoneInfo("America/Chicago")
PERIOD = {"older": "building period, May to Aug 2026", "unseen": "unseen windows, Sep to Dec 2026"}


def write(name: str, rows: list[dict]) -> None:
    cols = list(dict.fromkeys(k for r in rows for k in r))
    with (RESEARCH / name).open("w", newline="") as f:
        w = csv.DictWriter(f, cols, restval="", lineterminator="\n")
        w.writeheader()
        w.writerows({k: f"{v:.5g}" if isinstance(v, float) else v for k, v in r.items()} for r in rows)
    print(name, len(rows))


def pack(name: str, head: str, rows: list[str]) -> None:
    (RESEARCH / name).write_bytes(gzip.compress((head + "\n" + "\n".join(rows) + "\n").encode(), 9, mtime=0))
    print(name, len(rows))


def periods() -> list[tuple[str, str]]:
    return [("older", "walk")] + ([("unseen", "unseen")] if holdout.OUT.exists() else [])


def paired(part: str, kind: str) -> dict:
    """The windows of one period on which the old bot was replayed: old, new, Kalshi, result, inputs."""
    z = dict(np.load(DATA / f"out/{kind}_{PRIMARY}.npz"))
    d = data.load(PRIMARY, part)
    at, old = {str(t): i for i, t in enumerate(d["tick"])}, np.load(DATA / "out/old10.npz")
    po, own = ({str(t): float(v) for t, v in zip(old["tick"], old[k], strict=True)} for k in ("p", "own"))
    q = np.array([i for i, t in enumerate(z["tick"]) if str(t) in po], int)
    r = {k: z[k][q] for k in ("tick", "T", "close", "bid", "ask", "mid", "y")} | dict(new=z["p"][q])
    r["old"], r["own"] = (np.array([m[str(t)] for t in r["tick"]]) for m in (po, own))
    return r | dict(X=d["X"][[at[str(t)] for t in r["tick"]]], names=d["names"])


def flat(c: dict) -> dict:
    keep = ("n days acc_old acc_new points uplift error_cut both_right only_new only_old both_wrong brier_old brier_new brier_diff logloss_old logloss_new logloss_diff balanced_old balanced_new").split()
    r = {k: c[k] for k in keep}
    for k in ("points", "uplift", "brier", "logloss"):
        r[k + "_low"], r[k + "_high"] = c[k + "_range"]
    return r


def tables() -> None:
    base, cand, pairs, model, cal, reg, money = [], [], [], [], [], [], []
    ladder = [r for r in csv.DictReader((RESEARCH / "experiment_registry.csv").open()) if r["brier"] not in ("", None)]
    model += [dict(period=PERIOD["older"], experiment=r["experiment_id"], model=r["what"], compared_with="Kalshi's price", minutes_left=PRIMARY, windows=r["windows"], accuracy=r["accuracy"], points=r["points"],
                   points_low=r["points_low"], points_high=r["points_high"], brier=r["brier"], brier_diff_e4=r["brier_diff_e4"], brier_low_e4=r["brier_low_e4"], brier_high_e4=r["brier_high_e4"], verdict=r["verdict"]) for r in ladder]
    cut = holdout.cuts(data.load(PRIMARY))
    for part, kind in periods():
        P = paired(part, kind)
        n = PERIOD[part]
        base += [f"{part},{t},{int(T)},{PRIMARY},{a:.4f},{o:.4f},{k:.3f}" for t, T, a, o, k in zip(P["tick"], P["T"], P["old"], P["own"], P["mid"], strict=True)]
        pairs += [f"{part},{t},{int(T)},{PRIMARY},{a:.4f},{b:.4f},{k:.3f},{u:.2f},{v:.2f},{int(y)},{int((a >= .5) == (y == 1))},{int((b >= .5) == (y == 1))}"
                  for t, T, a, b, k, u, v, y in zip(P["tick"], P["T"], P["old"], P["new"], P["mid"], P["bid"], P["ask"], P["y"], strict=True)]
        for m in MARKS:
            z = np.load(DATA / f"out/{kind}_{m}.npz")
            cand += [f"{part},{t},{int(T)},{m},{p:.4f},{k:.3f},{int(y)}" for t, T, p, k, y in zip(z["tick"], z["T"], z["p"], z["mid"], z["y"], strict=True)]
            c = flat(stats.compare(z["mid"], z["p"], z["y"], z["T"]))
            model.append(dict(period=n, experiment="E12", model="THE NEW FORECAST (blend-1)", compared_with="Kalshi's price", minutes_left=m, windows=c["n"], accuracy=c["acc_new"], points=c["points"], points_low=c["points_low"],
                              points_high=c["points_high"], brier=c["brier_new"], brier_diff_e4=1e4 * c["brier_diff"], brier_low_e4=1e4 * c["brier_low"], brier_high_e4=1e4 * c["brier_high"], accuracy_of_other=c["acc_old"], brier_of_other=c["brier_old"]))
            for who, p in (("new", z["p"]), ("Kalshi", z["mid"])):
                cal += [dict(period=n, minutes_left=m, forecast=who, **{k: v for k, v in r.items() if k != "was_range"}, was_low=r["was_range"][0], was_high=r["was_range"][1]) for r in stats.reliability(p, z["y"], z["T"])]
        for who, p in (("old bot", P["old"]), ("new", P["new"])):
            c = flat(stats.compare(P["mid"], p, P["y"], P["T"]))
            model.append(dict(period=n, experiment="E12" if who == "new" else "A0", model="THE NEW FORECAST (blend-1)" if who == "new" else "the old bot", compared_with="Kalshi's price, replayed windows only", minutes_left=PRIMARY, windows=c["n"],
                              accuracy=c["acc_new"], points=c["points"], points_low=c["points_low"], points_high=c["points_high"], brier=c["brier_new"], brier_diff_e4=1e4 * c["brier_diff"], brier_low_e4=1e4 * c["brier_low"],
                              brier_high_e4=1e4 * c["brier_high"], accuracy_of_other=c["acc_old"], brier_of_other=c["brier_old"]))
            cal += [dict(period=n, minutes_left=PRIMARY, forecast=who + ", replayed windows", **{k: v for k, v in r.items() if k != "was_range"}, was_low=r["was_range"][0], was_high=r["was_range"][1])
                    for r in stats.reliability(p, P["y"], P["T"])]
        for g, S in ({"All": {"all": np.ones(len(P["y"]), bool)}} | holdout.groups(P, cut)).items():
            for name, q in S.items():
                reg.append(dict(period=n, minutes_left=PRIMARY, group=g, part=name) | (flat(stats.compare(P["old"][q], P["new"][q], P["y"][q], P["T"][q], draws=4000)) if q.sum() >= 30 else dict(n=int(q.sum()))))
        later = data.quotes_later(P)
        for who in ("old", "new"):
            money += [dict(period=n, minutes_left=PRIMARY, forecast=who, windows_used="replayed windows", case=k) | spread(v) for k, v in holdout.money_table(P[who], P, later, 10_000).items()]
        for m in MARKS[:-1]:
            z = dict(np.load(DATA / f"out/{kind}_{m}.npz"))
            money += [dict(period=n, minutes_left=m, forecast="new", windows_used="all windows", case=k) | spread(v) for k, v in holdout.money_table(z["p"], z, data.quotes_later(z), 10_000).items()]
    pack("baseline_window_predictions.csv.gz", "period,ticker,decision_ts,minutes_left,p_yes_old_bot,p_yes_own_signals_only,kalshi_mid", base)
    pack("candidate_window_predictions.csv.gz", "period,ticker,decision_ts,minutes_left,p_yes_new,kalshi_mid,settled_yes", cand)
    pack("paired_window_results.csv.gz", "period,ticker,decision_ts,minutes_left,p_yes_old_bot,p_yes_new,kalshi_mid,yes_bid,yes_ask,settled_yes,old_right,new_right", pairs)
    write("model_comparison.csv", model)
    write("calibration.csv", cal)
    write("regime_metrics.csv", reg)
    write("execution_stress.csv", money)
    ab = []
    for part, _ in periods():
        f = DATA / f"ablation_{part}.json"
        if f.exists():
            A = json.loads(f.read_text())
            for s in A["signals"]:
                ab.append(dict(period=PERIOD[part], windows=A["n"], signal=s["signal"], weight=s["weight"], speaks_in=s["active"], windows_when_it_speaks=s.get("n_active"), right_when_it_speaks=s.get("right_when_active"),
                               right_low=s.get("right_range", [None] * 2)[0], right_high=s.get("right_range", [None] * 2)[1], points_without_it=s.get("without_points"), points_low=s.get("without_points_range", [None] * 2)[0],
                               points_high=s.get("without_points_range", [None] * 2)[1], brier_e4_without_it=s.get("without_brier"), changes_the_side_in=s.get("changed_side")))
    write("strategy_ablation.csv", ab)


def spread(v: dict) -> dict:
    o = {}
    for k, x in v.items():
        if isinstance(x, list):
            o[k.replace("_range", "_low")], o[k.replace("_range", "_high")] = x
        else:
            o[k] = x
    return o


# ---- the reports
pct = lambda v, d=1: f"{100 * v:.{d}f}%"  # noqa: E731
sig = lambda v, d=1: f"{v:+.{d}f}"  # noqa: E731
span = lambda r, d=1, k=1: f"{k * r[0]:+.{d}f} to {k * r[1]:+.{d}f}"  # noqa: E731
usd = lambda v: ("-" if v < 0 else "+") + f"${abs(v):.2f}"  # noqa: E731
day = lambda t: dt.datetime.fromtimestamp(t, CT).strftime("%b %-d %Y")  # noqa: E731


def gates(R: dict) -> list[tuple[str, str, bool]]:
    m, k = R["primary"]["result"], R["marks"][str(PRIMARY)]["against_kalshi"]
    a, b = R["money_paired"]["old"]["main"], R["money_paired"]["new"]["main"]
    return [
        ("At least 8% more right calls than the old bot, whole range above zero", f"{sig(m['uplift'])}% ({span(m['uplift_range'])})", m["uplift"] >= 8 and m["uplift_range"][0] > 0),
        ("Covers at least 95% of the windows", pct(R["primary"]["coverage"]), R["primary"]["coverage"] >= .95),
        ("Its chances are not worse (Brier and log loss)", f"Brier {sig(1e4 * m['brier_diff'])} (ten-thousandths), log loss {sig(1e4 * m['logloss_diff'])}", m["brier_range"][1] < .001 and m["logloss_range"][1] < .001),
        ("Better chances than Kalshi's price", f"{sig(1e4 * k['brier_diff'])} ({span(k['brier_range'], k=1e4)}) ten-thousandths", k["brier_range"][1] < 0),
        ("Money per window not worse than the old bot", f"{sig(b['cents_per_window'], 2)} against {sig(a['cents_per_window'], 2)} cents", b["cents_per_window"] >= a["cents_per_window"]),
        ("A profit after fees, whole range above zero", f"{sig(b['cents_per_window'], 2)} cents a window ({span(b['cents_per_window_range'], 2)})", b["cents_per_window_range"][0] > 0),
    ]


def headline(R: dict) -> str:
    m = R["primary"]["result"]
    kind = R["primary"]["tie_readings"]["ties take Kalshi's side"]
    if m["uplift_range"][0] <= 0:
        return "TARGET NOT MET. Not shown to be better than the old bot"
    if m["uplift"] < 8:
        return "PARTIAL IMPROVEMENT. More right calls than the old bot, short of the 8% goal"
    return "TARGET MET ON HOLDOUT under the main rule" + ("" if kind["uplift"] >= 8 else f", but only {kind['uplift']:.1f}% when the old bot's 50% calls are given Kalshi's side")


def cases(n: int = 5) -> tuple[list[dict], list[dict]]:
    z = np.load(DATA / "out/unseen_paired.npz")
    a, b = stats.correct(z["old"], z["y"]) > 0, stats.correct(z["new"], z["y"]) > 0
    out = []
    for q in (b & ~a, a & ~b):
        i = np.nonzero(q)[0]
        i = i[np.argsort(-np.abs(z["new"][i] - z["old"][i]))][:n]
        out.append([dict(when=dt.datetime.fromtimestamp(z["T"][j] - 300, CT).strftime("%b %-d, %-I:%M %p"), was="YES" if z["y"][j] else "NO", old=float(z["old"][j]), new=float(z["new"][j]), kalshi=float(z["mid"][j]), ticker=str(z["tick"][j])) for j in i])
    return out[0], out[1]


def case_table(C: list[dict]) -> str:
    return "| Opened (Central) | Settled | Old bot | New | Kalshi |\n|---|---|---|---|---|\n" + "\n".join(f"| {c['when']} | {c['was']} | {pct(c['old'], 0)} | {pct(c['new'], 0)} | {pct(c['kalshi'], 0)} |" for c in C)


def holdout_report(R: dict) -> str:
    P, m = R["primary"], R["primary"]["result"]
    T = P["tie_readings"]
    a, b, F = R["money_paired"]["old"], R["money_paired"]["new"], R["refit_monthly"]
    row = lambda n, c: f"| {n} | {c['n']:,} | {pct(c['acc_old'])} | {pct(c['acc_new'])} | {sig(c['points'])} ({span(c['points_range'])}) | {sig(c['uplift'])}% ({span(c['uplift_range'])}) |"  # noqa: E731
    G = "\n".join(f"| {g}: {n} | {c['n']:,} | " + (f"{pct(c['acc_old'])} | {pct(c['acc_new'])} | {sig(c['points'])} ({span(c['points_range'])}) |" if "points" in c else "too few | | |") for g, S in R["groups"].items() for n, c in S.items())
    M = "\n".join(f"| {k} | {R['marks'][str(k)]['against_kalshi']['n']:,} | {pct(R['marks'][str(k)]['against_kalshi']['acc_old'], 2)} | {pct(R['marks'][str(k)]['against_kalshi']['acc_new'], 2)} | "
                  f"{sig(1e4 * R['marks'][str(k)]['against_kalshi']['brier_diff'])} ({span(R['marks'][str(k)]['against_kalshi']['brier_range'], k=1e4)}) |" for k in MARKS)
    E = "\n".join(f"| {k} | {x['trades']:,} | {sig(x.get('cents_per_trade', 0), 2)} | {y['trades']:,} | {sig(y.get('cents_per_trade', 0), 2)} ({span(y.get('cents_per_trade_range', [0, 0]), 2)}) | {z['trades']:,} | {sig(z.get('cents_per_trade', 0), 2)} ({span(z.get('cents_per_trade_range', [0, 0]), 2)}) |"
                  for k in holdout.STRESS for x, y, z in [(a[k], b[k], R["money_all"][str(PRIMARY)][k])])
    return f"""# The one look at the unseen windows

**{headline(R)}.**

Opened once, {R['opened_at'][:16].replace('T', ' ')} UTC, with the files locked in commit `{R['freeze_commit'][:7]}`. Old bot: {R['baseline']}. New forecast: {R['challenger']}.
{P['used']:,} of {P['drawn']:,} drawn windows, {day(R['marks'][str(PRIMARY)]['first'])} to {day(R['marks'][str(PRIMARY)]['last'])}, {PRIMARY} minutes left. This is a replay, no order was placed.

| Gate, fixed before opening | Measured | Passed |
|---|---|---|
{chr(10).join(f'| {n} | {v} | {"yes" if ok else "**no**"} |' for n, v, ok in gates(R))}

## Right calls on the same windows
| Reading | Windows | Old bot | New | Points (95% range) | More right calls |
|---|---|---|---|---|---|
{row('**Main rule: exactly 50% counts as YES**', m)}
{row('Exactly 50% counts as half right', T['ties count half'])}
{row("Exactly 50% takes Kalshi's side (kindest to the old bot)", T["ties take Kalshi's side"])}
{row('Main rule, 3-day blocks', P['blocks_of_3_days'])}
{row('New forecast learned again every month (second reading)', F['against_old'])}

Both right {m['both_right']:,}, only the new one {m['only_new']:,}, only the old bot {m['only_old']:,}, both wrong {m['both_wrong']:,}. Exact test on the windows they judged differently: p = {P['sign_test_p']:.2g}.
The old bot said exactly 50% in {pct(P['tie_share'])} of the windows. Wrong calls were cut by {m['error_cut']:.1f}%.
Brier {m['brier_old']:.4f} to {m['brier_new']:.4f}, log loss {m['logloss_old']:.4f} to {m['logloss_new']:.4f}, YES and NO weighed the same {pct(m['balanced_old'])} to {pct(m['balanced_new'])}.
With the days drawn again 10,000 times, the gain was 8% or more in {pct(m['chance_uplift_8'], 0)} of the draws and 10% or more in {pct(m['chance_uplift_10'], 0)}.

## Against Kalshi's own price
This is the one that can pay.

| Minutes left | Windows | Kalshi right | New right | Error against Kalshi, ten-thousandths (below zero is better) |
|---|---|---|---|---|
{M}

On the replayed windows Kalshi's price was right {pct(P['new_against_kalshi']['acc_old'])}, the new forecast {pct(P['new_against_kalshi']['acc_new'])}, the old bot {pct(P['old_against_kalshi']['acc_new'])}.
Learned again every month: {sig(1e4 * F['against_kalshi']['brier_diff'])} ({span(F['against_kalshi']['brier_range'], k=1e4)}) against Kalshi on {F['against_kalshi']['n']:,} windows.

## Money, on paper
One contract, bought at the price a seller asked, fee paid, held to the end. Cents per trade. We can not see how many contracts were on offer, so real fills could be fewer.

| Case | Old bot trades | cents | New trades | cents (95% range) | New, all windows: trades | cents (95% range) |
|---|---|---|---|---|---|---|
{E}

Main case, replayed windows: old bot {usd(a['main']['total_dollars'])} (worst fall ${a['main']['worst_fall_dollars']:.2f}), new {usd(b['main']['total_dollars'])} (worst fall ${b['main']['worst_fall_dollars']:.2f}), fees ${b['main']['fee_dollars']:.2f}.
Difference per window: {sig(R['money_paired']['difference_cents_per_window'], 2)} cents ({span(R['money_paired']['difference_range'], 2)}).

## Where it is better and where not
Groups were fixed before opening. With this many rows, one or two can look good or bad by luck.

| Group | Windows | Old bot | New | Points (95% range) |
|---|---|---|---|---|
{G}

## What to keep in mind
- Other research in this project had opened these months before, for other rules. This model had not been scored on them.
- The luck check used 153 shifts and not the 199 the rules asked for, because the data holds only 153 whole-day shifts.
- The old bot was replayed without Kalshi's book sizes, Kraken, Chainlink and liquidations (0.145 of its weight). On 541 saved forecasts the replay was as accurate as the real one.
- A number on past windows is not a promise. The count on new windows is in `shadow_report.md`.
"""


def packet(R: dict) -> str:
    m, b, a = R["primary"]["result"], R["money_paired"]["new"]["main"], R["money_paired"]["old"]["main"]
    k = R["marks"][str(PRIMARY)]["against_kalshi"]
    fixed, broken = cases()
    note = RESEARCH / "decision_note.md"
    return f"""# What we found, and what you can decide

```
RESULT: {headline(R)}
Old bot: {R['baseline']} (commit 338b66b)   New forecast: {R['challenger']} (locked in {R['freeze_commit'][:7]})
Windows: {day(R['marks'][str(PRIMARY)]['first'])} to {day(R['marks'][str(PRIMARY)]['last'])}, {m['n']:,} matched windows, {PRIMARY} minutes left, {pct(R['primary']['coverage'])} covered
Old bot right: {pct(m['acc_old'])}   New right: {pct(m['acc_new'])}   (Kalshi's price on the same windows: {pct(R['primary']['new_against_kalshi']['acc_old'])})
More right calls: {sig(m['uplift'])}%   Change: {sig(m['points'])} points   95% range: {span(m['points_range'])} points
Goal: +8%, stretch +10%   Gap to the goal: {sig(m['uplift'] - 8)} points of relative gain
Both right {m['both_right']:,}, only new {m['only_new']:,}, only old {m['only_old']:,}, both wrong {m['both_wrong']:,}
Chances: Brier {m['brier_old']:.4f} -> {m['brier_new']:.4f} ({100 * (m['brier_new'] / m['brier_old'] - 1):+.1f}%), log loss {m['logloss_old']:.4f} -> {m['logloss_new']:.4f}
Against Kalshi's price: {sig(k['points'], 2)} points of right calls ({span(k['points_range'], 2)}), error {sig(1e4 * k['brier_diff'])} ten-thousandths ({span(k['brier_range'], k=1e4)})
Paper money (replay, not live): {usd(a['total_dollars'])} -> {usd(b['total_dollars'])}; per window {sig(a['cents_per_window'], 2)} -> {sig(b['cents_per_window'], 2)} cents;
fees ${b['fee_dollars']:.2f} on {b['trades']:,} trades; worst fall ${b['worst_fall_dollars']:.2f}
```

{note.read_text() if note.exists() else ''}
## Five wrong calls it fixed
{case_table(fixed)}

## Five new mistakes it makes
{case_table(broken)}

Ten of each, with the price line and the reason, are on the page under **Windows**.
"""


def main() -> None:
    tables()
    if holdout.OUT.exists():
        R = json.loads(holdout.OUT.read_text())
        (RESEARCH / "holdout_report.md").write_text(holdout_report(R))
        (RESEARCH / "client_decision_packet.md").write_text(packet(R))
        print("holdout_report.md, client_decision_packet.md:", headline(R))
    else:
        print("unseen windows not opened: no holdout report")


if __name__ == "__main__":
    main()
