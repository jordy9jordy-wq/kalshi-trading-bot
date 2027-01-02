"""A lead found AFTER the opening, so it proves nothing by itself: buy only when the forecast beats price plus fee by 2 cents, 10 minutes left.
It was one of 30 money numbers (6 cases, 5 times). Written before this check ran: a real lead stays above zero in both periods when the price of
one minute later is paid; at or below zero on the unseen windows ends it. python -m research.lab.lead"""

from __future__ import annotations

import json

import numpy as np

from . import data, money
from .paths import DATA, PRIMARY, RESULTS

CASES = {"at once": {}, "one minute later": dict(later=True), "one cent worse": dict(worse=0.01), "one minute later and one cent worse": dict(later=True, worse=0.01)}


def main() -> None:
    R = dict(rule="buy one contract with 10 minutes left when the forecast beats price plus fee by more than 2 cents, hold to the end", numbers_looked_at=30, judged_at_new_trades=1000, periods={})
    for name, kind in (("building period", "walk"), ("unseen windows", "unseen")):
        z = dict(np.load(DATA / f"out/{kind}_{PRIMARY}.npz"))
        bid2, ask2 = data.quotes_later(z)
        R["periods"][name] = {}
        for k, kw in CASES.items():
            kw = dict(kw)
            if kw.pop("later", False):
                kw |= dict(bid2=bid2, ask2=ask2)
            R["periods"][name][k] = money.summary(money.trades(z["p"], z["bid"], z["ask"], z["y"], margin=0.02, **kw), z["T"], 10_000)
    (RESULTS / "lead.json").write_text(json.dumps(R, indent=1) + "\n")
    for n, c in R["periods"].items():
        for k, s in c.items():
            print(n, "|", k, "|", s["trades"], round(s["cents_per_trade"], 2), [round(v, 2) for v in s["cents_per_trade_range"]])


if __name__ == "__main__":
    main()
