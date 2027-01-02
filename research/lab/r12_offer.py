"""Round two, R12: offer the buyer's price for 5 seconds first, or pay at once (rules in research/round_two_protocol.md).

    python -m research.lab.r12_offer      # reads Kalshi's public trades around the 381 winter buys of R10 (kept in LAB_DATA/r2/r10/attack/tr.db), writes results_data/r12_offer.json
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
import time
import urllib.request

import numpy as np

from . import money, stats
from . import r10_market as r10
from .paths import DATA, RESULTS

TRADES = DATA / "r2/r10/attack/tr.db"
URL = "https://api.elections.kalshi.com/trade-api/v2/historical/trades"
CAP, WAIT = 0.80, 5.0


def trades(jobs: list[tuple[str, int]]) -> dict:
    """(ticker, second) -> [seconds later, YES price, contracts, the taker bought YES, block trade], from a minute before to a minute after."""
    TRADES.parent.mkdir(parents=True, exist_ok=True)
    q = sqlite3.connect(TRADES, isolation_level=None)
    q.execute("create table if not exists w(ticker text,T int,pages int,n int,trades text,primary key(ticker,T))")
    have = {(t, s): json.loads(x) for t, s, x in q.execute("select ticker,T,trades from w")}
    for t, s in jobs:
        if (t, s) in have:
            continue
        got, cur, pages = [], "", 0
        while pages == 0 or cur:
            ask = urllib.request.Request(f"{URL}?ticker={t}&min_ts={s - 60}&max_ts={s + 61}&limit=1000" + (f"&cursor={cur}" if cur else ""), headers={"User-Agent": "candles"})
            with urllib.request.urlopen(ask, timeout=30) as r:
                page = json.loads(r.read())
            got, cur, pages = got + page["trades"], page.get("cursor") or "", pages + 1
            time.sleep(0.3)
        at = lambda x: round(dt.datetime.fromisoformat(x["created_time"]).timestamp() - s, 3)  # noqa: B023, E731
        have[t, s] = sorted([at(x), float(x["yes_price_dollars"]), float(x["count_fp"]), int(x["taker_side"] == "yes"), int(bool(x.get("is_block_trade")))] for x in got)
        q.execute("insert into w values(?,?,?,?,?)", (t, s, pages, len(got), json.dumps(have[t, s])))
    return have


def ways(tape: list, yes: bool, pay: float, gap: float, chance: float, win: bool) -> tuple[list[float], list[bool]]:
    """What the three ways make on one buy: at once, offer first (last in the queue), offer first (any trade at our price). And which offers were filled."""
    ours = [(s, p if yes else 1 - p) for s, p, _, taker, block in tape if taker == int(yes) and not block]
    theirs = [(s, p if yes else 1 - p) for s, p, _, taker, block in tape if taker != int(yes) and not block]
    fee = lambda p: float(money.fee(np.array(p)))  # noqa: E731
    net = lambda p: win - p - fee(p)  # noqa: E731
    if_fair = lambda p: net(p) if p <= CAP + 1e-9 and chance - p - fee(p) > r10.MARGIN else 0.0  # noqa: E731
    buyer = lambda after: next((p for s, p in ours if s >= after), pay)  # the first real buyer of our side; the quote when nobody came within the minute  # noqa: E731
    bid = round(pay - gap, 4)
    below = any(0 <= s < WAIT and p < bid - 1e-9 for s, p in theirs)
    at = any(0 <= s < WAIT and p <= bid + 1e-9 for s, p in theirs)
    late = if_fair(buyer(WAIT))
    return [if_fair(buyer(0.0)), net(bid) if below else late, net(bid) if at else late], [below, at]


def main() -> None:
    r = r10.buys(r10.early, True, CAP)
    seen = [r10.early(m) for m in (10, 7)]
    chance = {(str(t), int(T)): p for d in seen for t, T, p in zip(d["tick"], d["T"], d["p"], strict=True)}
    ok = np.nonzero(r["ok"])[0]
    keys = [(str(r["tick"][i]), int(r["T"][i])) for i in ok]
    tape = trades(keys)
    net, filled = [], []
    for i, k in zip(ok, keys, strict=True):
        yes = r["side"][i] == 1
        a, b = ways(tape[k], yes, r["pay"][i], r["gap"][i], chance[k] if yes else 1 - chance[k], bool(r["win"][i]))
        net.append(a)
        filled.append(b)
    net, filled, w = 100 * np.array(net), np.array(filled), stats.Days(r["close"] - 900)

    def cents(v: np.ndarray) -> list[float]:
        full = np.zeros(len(r["ok"]))
        full[ok] = v
        return [round(float(x), 2) for x in (v.mean(), *stats.rng(w.sums(full) / np.maximum(w.sums(r["ok"].astype(float)), 1)))]

    R = dict(
        what="The 381 winter buys of R10, cents a buy after fees with the 95% range, at prices from Kalshi's public trades. No buy counts as zero.",
        buys=len(ok), pay_at_once=cents(net[:, 0]), offer_first=cents(net[:, 1]), offer_first_loose=cents(net[:, 2]),
        offer_minus_at_once=cents(net[:, 1] - net[:, 0]), loose_minus_at_once=cents(net[:, 2] - net[:, 0]), offers_filled=[round(float(x), 3) for x in filled.mean(0)],
        at_once_where_the_offer_was_filled=[round(float(net[filled[:, k], 0].mean()), 2) for k in (0, 1)], at_once_where_not=[round(float(net[~filled[:, k], 0].mean()), 2) for k in (0, 1)],
    )  # fmt: skip
    (RESULTS / "r12_offer.json").write_text(json.dumps(R, indent=1) + "\n")
    print(json.dumps(R, indent=1))


if __name__ == "__main__":
    main()
