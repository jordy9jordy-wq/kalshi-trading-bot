"""Replay of the money rule at Kalshi's quoted prices. One contract, held to settlement. Never sends an order."""

from __future__ import annotations

import numpy as np

from .stats import Days, rng

RATE = 0.07


def fee(price: np.ndarray, rate: float = RATE) -> np.ndarray:
    return rate * price * (1 - price)


def trades(
    p: np.ndarray,
    bid: np.ndarray,
    ask: np.ndarray,
    y: np.ndarray,
    margin: float = 0.0,
    worse: float = 0.0,
    cap: float | None = None,
    bid2: np.ndarray | None = None,
    ask2: np.ndarray | None = None,
    rate: float = RATE,
) -> dict:
    """Decide on the quotes at T. Pay the quotes at T, or one minute later (bid2, ask2). Quotes outside 1c..99c are not tradable."""
    cy, cn = ask, 1 - bid
    ey, en = p - cy - fee(cy, rate), (1 - p) - cn - fee(cn, rate)
    s = np.where((ey > margin) & (ey >= en), 1, np.where(en > margin, -1, 0))
    b, a = (bid, ask) if bid2 is None else (bid2, ask2)
    pay = np.where(s == 1, a, 1 - b) + worse
    ok = np.isfinite(pay) & (pay >= 0.01) & (pay <= 0.99) & (s != 0)
    if cap is not None:
        ok &= (np.where(s == 1, cy, cn) <= cap) & (pay <= cap)
    win = np.where(s == 1, y == 1, y == 0)
    pay0 = np.nan_to_num(pay, nan=0.5)
    gross = np.where(ok, win - pay0, 0.0)
    cost = np.where(ok, fee(np.clip(pay0, 0, 1), rate), 0.0)
    return dict(
        side=np.where(ok, s, 0),
        pay=np.where(ok, pay0, np.nan),
        win=np.where(ok, win, False),
        gross=gross,
        fee=cost,
        net=gross - cost,
        ok=ok,
    )


def drawdown(net: np.ndarray, t: np.ndarray) -> float:
    c = np.cumsum(net[np.argsort(t, kind="stable")])
    return float(np.max(np.maximum.accumulate(np.r_[0.0, c]) - np.r_[0.0, c]))


def summary(r: dict, t: np.ndarray, draws: int = 10_000) -> dict:
    ok, net = r["ok"], r["net"]
    D = Days(t, draws)
    k = int(ok.sum())
    if k == 0:
        return dict(windows=int(len(net)), trades=0)
    per = D.sums(net) / np.maximum(D.sums(ok.astype(float)), 1)
    g, loss = net[net > 0].sum(), -net[net < 0].sum()
    return dict(
        windows=int(len(net)),
        trades=k,
        won=float(r["win"][ok].mean()),
        needed=float((r["pay"][ok] + r["fee"][ok]).mean()),
        paid=float(np.nanmean(r["pay"][ok])),
        cents_per_trade=float(100 * net[ok].mean()),
        cents_per_trade_range=rng(100 * per),
        cents_per_window=float(100 * net.mean()),
        cents_per_window_range=rng(100 * D.mean(net)),
        before_fees_cents=float(100 * r["gross"][ok].mean()),
        fees_cents=float(100 * r["fee"][ok].mean()),
        total_dollars=float(net.sum()),
        gross_dollars=float(r["gross"].sum()),
        fee_dollars=float(r["fee"].sum()),
        worst_fall_dollars=drawdown(net, t),
        profit_factor=float(g / loss) if loss else None,
    )
