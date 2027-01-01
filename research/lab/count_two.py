"""Counts strategy two beside the old strategy on windows that opened after its lock. Public data only, no key, no orders.

    LAB_DATA=WORKDIR python -m research.lab.count_two                      # adds the whole days that are new, up to yesterday (UTC)
    LAB_DATA=WORKDIR python -m research.lab.count_two 2026-08-20 2026-08-21   # a rehearsal on older days, printed only

The forecast and the rule are the bot's own code and file (src/strategy/value_hold.py, config/strategy_two_forecast.json); their hashes are
checked at every start. Prices: Kalshi's quote at the end of the minute, Coinbase's trades. It pays the seller's price at once, as the
bot does. The old strategy's side comes from research/results_data/shadow_windows.csv.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import sys
import time

import numpy as np

from src.strategy import value_hold as V

from . import coinbase_days, money, shadow, stats
from .freeze import ROOT, sha
from .parity import NEED, quotes, tape
from .paths import DATA, RESEARCH, RESULTS
from .r13_flip import read

LOCK = RESEARCH / "strategy_two_lock.json"
LOCKED = ("config/strategy_two_forecast.json", "src/strategy/value_hold.py")
ROWS = RESULTS / "strategy_two_windows.csv"
COLS = ["ticker", "open_ts", "settled_yes", *(f"{c}_{m}" for m in (10, 7) for c in ("chance", "yes_bid", "yes_ask", "later_bid", "later_ask", "changes"))]
FIRST_LOOK, JUDGED = 300, 1000


def lock() -> None:
    """Written once, before the first window that counts opens."""
    if LOCK.exists():
        raise SystemExit("locked already")
    LOCK.write_text(json.dumps(dict(locked_at=int(time.time()), files={f: sha(ROOT / f) for f in LOCKED}), indent=1) + "\n")


def guard() -> int:
    man = json.loads(LOCK.read_text())
    for f, h in man["files"].items():
        if sha(ROOT / f) != h:
            raise SystemExit("changed since the lock: " + f)
    return man["locked_at"]


def windows(days: list[int], after: int) -> list[dict]:
    """Both looks of every window that opened on these days."""
    (DATA / "raw").mkdir(parents=True, exist_ok=True)
    shadow.kalshi(DATA, days[0], days[-1] + 86400)
    f = DATA / "idx.json"
    if not f.exists():
        shadow_index(f, days[0])
    known = [tuple(x) for x in json.loads(f.read_text())]
    new = coinbase_days.newest()
    known.append(new)
    K, P = tape()
    out = []
    for d in days:
        coinbase_days.day(d, known)
        z = np.load(DATA / f"raw/cbday/{d}.npz")
        if z["trades"] != z["expected"]:
            raise SystemExit("trades missing")
        last, s = z["last"], int(z["start"])
        i = np.maximum.accumulate(np.where(np.isfinite(last), np.arange(len(last)), 0))
        price, hole = last[i], np.arange(len(last)) - i
        if not closes_of(d):  # Kalshi moves old windows to another list after some weeks: say so instead of counting nothing
            raise SystemExit(f"Kalshi gave no settled windows for {dt.datetime.fromtimestamp(d, dt.UTC):%b %-d %Y}")
        for o, tick in sorted((c - 900, t) for t, c in closes_of(d)):
            if o < after:
                continue
            r = dict(ticker=tick, open_ts=o, settled_yes=int(P[o + 900] == 1))
            for m in (10, 7):
                T = o + 900 - 60 * m
                q = K.get((tick, T))
                a, b = T - NEED - s, T - s
                if q is None or q[0] is None or q[1] is None or not 0 <= q[0] < q[1] <= 1 or q[1] - q[0] > 0.2 or b > len(price) or not V.no_holes(hole[a:b], NEED - (T - o)):
                    continue
                x = V.inputs(T, o, price[a:b], quotes(K, tick, T), P)
                r |= {f"chance_{m}": round(V.chance_of_yes(MODEL[str(m)], x), 4), f"yes_bid_{m}": q[0], f"yes_ask_{m}": q[1]}
                r[f"changes_{m}"] = read([K[tick, e][:2] for e in range(o + 60, T + 1, 60) if (tick, e) in K], 0.05)["flips"]
                n = K.get((tick, T + 60))  # the same market one minute later: does the result hang on buying at once?
                if n and n[0] is not None and n[1] is not None:
                    r |= {f"later_bid_{m}": n[0], f"later_ask_{m}": n[1]}
            out.append(r)
    return out


def closes_of(d: int) -> list[tuple[str, int]]:
    import sqlite3

    with sqlite3.connect(DATA / "raw/k.db") as q:
        return q.execute("select ticker, close_ts from m where close_ts - open_ts = 900 and open_ts >= ? and open_ts < ?", (d, d + 86400)).fetchall()


def shadow_index(f: object, start: int) -> None:
    """A few trade numbers with their times, so that a day's first trade is found fast."""
    new = coinbase_days.newest()
    P, step = [new], 400_000
    while P[-1][1] > start - 86400:
        P.append(coinbase_days.at(P[-1][0] - step))
    f.write_text(json.dumps(P))


# What is counted: name, highest price, only the side Kalshi's price favors, room below break-even. The first is the main one, the others run beside
# it and decide nothing. Added Dec 31 2026 (R10 and R11 in round_two_protocol.md), before the lock
RULES = (
    ("With the market: Kalshi's favorite at 80 cents or less", 0.80, True, 0.02),
    ("The same, right up to break-even", 0.80, True, 0.0),
    ("Either side at 50 cents or less, the first version", 0.50, False, 0.02),
    ("Either side at 80 cents or less", 0.80, False, 0.02),
)


def bets(L: list[dict], cap: float | None, favorite_only: bool = False, room: float = 0.02) -> dict:
    """The rule: 10 minutes left, then 7 if nothing was bought."""
    f = lambda k: np.array([float(r[k]) if r.get(k) not in (None, "") else np.nan for r in L])  # noqa: E731
    y = f("settled_yes")
    a, b = (money.trades(f(f"chance_{m}"), f(f"yes_bid_{m}"), f(f"yes_ask_{m}"), y, margin=room, cap=cap and cap + 1e-9) for m in (10, 7))
    if favorite_only:
        for r, m in ((a, 10), (b, 7)):
            r["ok"] = r["ok"] & (r["side"] == np.sign(np.round(f(f"yes_bid_{m}") + f(f"yes_ask_{m}") - 1, 6)))
            r |= {k: np.where(r["ok"], r[k], 0.0) for k in ("gross", "fee", "net")}
    late = ~a["ok"] & b["ok"]
    return {k: np.where(late, b[k], a[k]) for k in ("side", "pay", "win", "gross", "fee", "net")} | dict(ok=a["ok"] | b["ok"], late=late)


def minute_later(L: list[dict], b: dict) -> dict:
    """The same buys at the seller's price one minute later. No price, or 99 cents and more by then: not bought."""
    f = lambda k: np.array([float(r[k]) if r.get(k) not in (None, "") else np.nan for r in L])  # noqa: E731
    bid, ask = (np.where(b["late"], f(f"later_{k}_7"), f(f"later_{k}_10")) for k in ("bid", "ask"))
    pay = np.where(b["side"] == 1, ask, 1 - bid)
    ok = b["ok"] & np.isfinite(pay) & (pay >= 0.01) & (pay <= 0.99)
    pay = np.where(ok, pay, 0.5)
    fee = money.fee(pay)
    return b | dict(ok=ok, pay=pay, fee=np.where(ok, fee, 0.0), gross=np.where(ok, b["win"] - pay, 0.0), net=np.where(ok, b["win"] - pay - fee, 0.0))


def by_changes(L: list[dict], b: dict, t: np.ndarray) -> str:
    """The main rule's buys by how often the lead had changed hands before the buy. Shown, decides nothing (R13 in round_two_protocol.md)."""
    f = lambda m: np.array([float(r[f"changes_{m}"]) if r.get(f"changes_{m}") not in (None, "") else np.nan for r in L])  # noqa: E731
    k = np.where(b["late"], f(7), f(10))
    say = []
    for name, part in (("none or one", k <= 1), ("two", k == 2), ("three or more", k >= 3)):
        x = b | {c: np.where(part, b[c], 0.0) for c in ("net", "gross", "fee")} | dict(ok=b["ok"] & part)
        say.append(f"{name} {int(x['ok'].sum()):,} buys" + (f" at {money.summary(x, t)['cents_per_trade']:+.1f} cents" if int(b["ok"].sum()) >= JUDGED and x["ok"].any() else ""))
    return "- Beside the main one, by how often the lead had changed hands before the buy: " + ", ".join(say) + f". It decides nothing; no result before {JUDGED:,} buys."


def old_bets(L: list[dict]) -> dict | None:
    """The old strategy's side at 40 to 50 cents, where the other count has its forecast."""
    P = {r["ticker"]: r for r in shadow.read(shadow.LOG) if r["minutes_left"] == "10" and r["p_yes_old_bot"]}
    if not P:
        return None
    f = lambda k: np.array([float(P[r["ticker"]][k]) if r["ticker"] in P else np.nan for r in L])  # noqa: E731
    p, y = f("p_yes_old_bot"), np.array([float(r["settled_yes"]) for r in L])
    o = money.trades(p, f("yes_bid"), f("yes_ask"), y, cap=0.50)
    ok = o["ok"] & (o["pay"] >= 0.40) & (f("old_has_opinion") == 1)
    return o | dict(ok=ok, known=np.isfinite(p)) | {c: np.where(ok, o[c], 0.0) for c in ("net", "gross", "fee")}


def report(L: list[dict], since: int) -> str:
    t = np.array([int(r["open_ts"]) for r in L])
    day = dt.datetime.fromtimestamp(since, dt.UTC) - dt.timedelta(hours=6)
    out = ["# Strategy two, the count on new windows", "", f"Locked {day:%b %-d %Y, %-I:%M %p} Central. {len(L):,} windows opened since then. Paper only.", ""]
    blind = sum(r.get("chance_10") in (None, "") and r.get("chance_7") in (None, "") for r in L)
    if blind:
        out += [f"{blind:,} of them had no usable prices at either look and no buy.", ""]
    for name, cap, favorite, room in RULES:
        b = bets(L, cap, favorite, room)
        n = int(b["ok"].sum())
        line = f"- {name}: {n:,} buys"
        for k, what in ((FIRST_LOOK, "first look"), (JUDGED, "the verdict")):
            if n >= k:
                s = money.summary(shadow.first_trades(b, t, k), t)
                lo, hi = s["cents_per_trade_range"]
                word = "losing: it ends here" if hi < 0 else "makes money on paper" if lo > 0 and k == JUDGED else "not shown either way"
                x = money.summary(shadow.first_trades(minute_later(L, b), t, k), t)
                line += f". On the first {k:,}, {what}: {s['cents_per_trade']:+.1f} cents a contract ({lo:+.1f} to {hi:+.1f}), {word}; bought a minute later {x['cents_per_trade']:+.1f}"
        out.append(line + ("." if n >= FIRST_LOOK else f". Nothing is said before {FIRST_LOOK}."))
    out.append(by_changes(L, bets(L, *RULES[0][1:]), t))
    o = old_bets(L)
    if o is not None:
        k = o["known"]
        two = bets(L, 0.50)
        d = np.where(k, two["net"] - o["net"], 0.0)[k]
        out.append(f"- The old strategy on the {int(k.sum()):,} windows where it could be replayed: {int(o['ok'].sum()):,} buys.")
        if int(two["ok"][k].sum()) >= FIRST_LOOK:
            lo, hi = stats.rng(100 * stats.Days(t[k]).mean(d))
            out.append(f"- Strategy two against the old one, cents a window: {100 * d.mean():+.2f} ({lo:+.2f} to {hi:+.2f}).")
    return "\n".join([*out, "", "Rules and what ends it: `strategy_two.md`. Again: `LAB_DATA=WORKDIR python -m research.lab.count_two`.", ""])


def main(argv: list[str]) -> None:
    day = lambda s: int(dt.datetime.fromisoformat(s).replace(tzinfo=dt.UTC).timestamp())  # noqa: E731
    today = int(time.time()) // 86400 * 86400
    if argv:
        a, b = map(day, argv)
        if b >= 1788220800:
            raise SystemExit("rehearsals only on days up to Aug 31 2026")
        L = windows(list(range(a, b + 1, 86400)), 0)
        print(report(L, 0))
        return
    since = guard()
    L = shadow.read(ROWS)
    first = max(since, max((int(r["open_ts"]) for r in L), default=0) + 900)
    days = list(range(first // 86400 * 86400, today, 86400))
    if days:
        L += windows(days, first)
        with ROWS.open("w", newline="") as f:
            w = csv.DictWriter(f, COLS, lineterminator="\n")
            w.writeheader()
            w.writerows(L)
    text = report(L, since)
    (RESEARCH / "strategy_two_count.md").write_text(text)
    print(text)


MODEL = json.loads((ROOT / "config/strategy_two_forecast.json").read_text())["minutes_left"]

if __name__ == "__main__":
    lock() if sys.argv[1:] == ["lock"] else main(sys.argv[1:])
