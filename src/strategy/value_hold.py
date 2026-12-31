"""Strategy two: one buy a window when the forecast beats Kalshi's price, held to the end.

The rules, where each one comes from and what ends the trial: research/strategy_two.md.
On only with ``strategy.profile: value_hold`` (config/settings.strategy2.yaml), paper only.

The forecast is a short list of numbers (config/strategy_two_forecast.json) on inputs the
bot has at that second: Kalshi's quotes, Coinbase's price second by second, the hour and
the last four results. It starts from Kalshi's price and moves a little away from it.
"""

from __future__ import annotations

import json
import math
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import numpy as np
import structlog

from src.config import StrategyConfig
from src.data.models import MarketSnapshot, PriceTick, TradeSignal
from src.strategy.edge_detector import EdgeDetector

logger = structlog.get_logger()

TAG = "value_hold"
HOUR = 3600
WINDOW = 900
LOOK_SECONDS = 20.0  # a look must fall in the first seconds after its minute
MAX_HOLE_SECONDS = 60  # no trade in the last hour's prices for longer than this: no forecast


class SecondPrices:
    """The last trade of every second, for a little over an hour."""

    KEEP = HOUR + 60

    def __init__(self) -> None:
        self._last: dict[int, float] = {}

    def add(self, tick: PriceTick) -> None:
        second = int(tick.timestamp.timestamp())
        self._last[second] = float(tick.price)
        if len(self._last) > 2 * self.KEEP:
            floor = max(self._last) - self.KEEP
            self._last = {s: p for s, p in self._last.items() if s >= floor}

    def fill(self, newest_first: list[PriceTick]) -> None:
        """Older trades, fetched at start. Seconds the live feed already has are kept."""
        for tick in newest_first:
            self._last.setdefault(int(tick.timestamp.timestamp()), float(tick.price))

    def closes(self, until: int, count: int) -> np.ndarray | None:
        """Prices of the ``count`` seconds before ``until``; a quiet second keeps the last price.

        None when the record starts too late or has a hole.
        """
        first = until - count
        out = np.empty(count)
        price, seen = None, first
        for s in range(first - MAX_HOLE_SECONDS, first):
            if s in self._last:
                price, seen = self._last[s], s
        for k in range(count):
            s = first + k
            if s in self._last:
                price, seen = self._last[s], s
            if price is None or s - seen > MAX_HOLE_SECONDS:
                return None
            out[k] = price
        return out


def _logit(p: float) -> float:
    p = min(max(p, 0.005), 0.995)
    return math.log(p / (1 - p))


def inputs(
    now: int,
    open_ts: int,
    closes: np.ndarray,
    quotes: list[tuple[float, float, float]],
    results: Mapping[int, int],
) -> dict[str, float]:
    """The forecast's inputs at second ``now``, worked out as research/lab/features.py does.

    ``closes``: HOUR + 5 prices, the last one from the second before ``now``.
    ``quotes``: (time, YES bid, YES ask), oldest first, the last one is the current one.
    ``results``: 1 for YES and -1 for NO, by the second a window closed.
    """
    n = len(closes)
    log = np.log(closes)
    step = np.abs(np.diff(log))
    five = (log[5:] - log[:-5]) ** 2 / 5
    vol = {w: max(math.sqrt(five[-w:].mean()), 1e-6) for w in (60, 300, 900, HOUR)}
    mixed = math.sqrt(0.4 * vol[300] ** 2 + 0.4 * vol[900] ** 2 + 0.2 * vol[HOUR] ** 2)

    left = open_ts + WINDOW - now
    unsure = math.sqrt(left - 60 + 20.33)  # the result is the average of the last 60 seconds
    opened = n - (now - open_ts)
    price = closes[-1]
    away = math.log(price / closes[opened - 60 : opened].mean())

    _, bid, ask = quotes[-1]
    mid = (bid + ask) / 2
    last_minute = [q for q in quotes if q[0] > now - 60]

    def mid_ago(minutes: int) -> float:
        old = [q for q in quotes if now - 60 * minutes - 30 < q[0] <= now - 60 * minutes]
        return (old[-1][1] + old[-1][2]) / 2 if old else mid

    def z(v: float) -> float:
        return min(max(away / (v * unsure), -6.0), 6.0)

    out = {
        "k_logit": _logit(mid),
        "k_spread": ask - bid,
        "k_hi": max(q[1] for q in last_minute) - mid if last_minute else 0.0,
        "k_lo": mid - min(q[2] for q in last_minute) if last_minute else 0.0,
        "dist_bp": away * 1e4,
        "z300": z(vol[300]),
        "z900": z(vol[900]),
        "z3600": z(vol[HOUR]),
        "z": z(mixed),
        "lvol": math.log(mixed * 1e4),
        "vr_5_60": math.log(vol[300] / vol[HOUR]),
        "vr_1_15": math.log(vol[60] / vol[900]),
    }
    for k in (1, 2, 3):
        out[f"k_dlogit{k}"] = out["k_logit"] - _logit(mid_ago(k))
    out["fv"] = _logit(0.5 * math.erfc(-out["z"] / math.sqrt(2)))
    out["fv_gap"] = out["fv"] - out["k_logit"]
    for w in (5, 15, 30, 60, 180, 300, 900, HOUR):
        move = (log[-1] - log[-1 - w]) / (mixed * math.sqrt(w))
        out[f"r{w}"] = min(max(move, -8.0), 8.0)
    for w in (60, 300, 900):
        out[f"pe{w}"] = (log[-1] - log[-1 - w]) / max(step[-w:].sum(), 1e-12)
    high, low = closes[-HOUR:].max(), closes[-HOUR:].min()
    out["rngpos"] = (price - low) / max(high - low, 1e-9) * 2 - 1
    out["twap_gap"] = min(max(math.log(price / closes[-300:].mean()) / (mixed * 17), -6.0), 6.0)
    hour = (now % 86400) / HOUR
    out["h_sin"], out["h_cos"] = math.sin(hour / 12 * math.pi), math.cos(hour / 12 * math.pi)
    out["weekend"] = float((now // 86400 + 4) % 7 in (0, 6))
    past = [results.get(open_ts - WINDOW * k, 0) for k in range(4)]
    out["prev1"], out["prev2"], out["prev3"] = (float(x) for x in past[:3])
    out["streak"] = past[0] + 0.7 * past[1] + 0.49 * past[2] + 0.34 * past[3]
    return out


def chance_of_yes(model: dict, values: Mapping[str, float]) -> float:
    """The mean of the model's straight-line parts, taken on the log-odds."""
    odds = []
    for part in model["parts"]:
        total = part["intercept"]
        for name, mean, scale, weight in zip(
            part["cols"], part["mean"], part["scale"], part["coef"], strict=True
        ):
            total += weight * min(max((values[name] - mean) / scale, -5.0), 5.0)
        odds.append(total)
    return 1 / (1 + math.exp(-sum(odds) / len(odds)))


def worth_buying(
    chance: float, bid: float, ask: float, margin: float, cap: float
) -> tuple[str, float] | None:
    """(side, room in dollars) when a side is worth ``margin`` more than price plus taker fee."""
    offers = []
    for side, value, cost in (("yes", chance, ask), ("no", 1 - chance, 1 - bid)):
        cost = round(cost, 4)
        if 0.01 <= cost <= 0.99:
            fee = float(EdgeDetector.compute_fee_dollars(100, cost, is_maker=False)) / 100
            offers.append((value - cost - fee, side, cost))
    if not offers:
        return None
    room, side, cost = max(offers)
    if room <= margin or (cap > 0 and cost > cap):
        return None
    return side, room


@dataclass
class Step:
    """What the bot should do now."""

    signals: list[TradeSignal] = field(default_factory=list)
    cancel: bool = False  # take the waiting order out first
    note: str = ""


class ValueHold:
    """Decides, once with 10 and once with 7 minutes left. See the module text."""

    def __init__(
        self,
        config: StrategyConfig,
        max_price: float,
        settled: Callable[[], list[dict]],
        forecast: dict | None = None,
    ) -> None:
        self._config = config
        self._max_price = max_price
        self._settled = settled
        path = Path(config.value_hold_forecast)
        if not path.is_absolute():
            path = Path(__file__).resolve().parents[2] / path
        self._forecast = forecast or json.loads(path.read_text())
        self._marks = sorted((int(m) for m in self._forecast["minutes_left"]), reverse=True)
        self.prices = SecondPrices()
        self._quotes: dict[str, deque[tuple[float, float, float]]] = {}
        self._looked: dict[str, set[int]] = {}
        self._waiting: dict[str, tuple[str, float, int]] = {}  # side, since, minutes-left model
        self.last_analysis: dict = {}

    def _results(self) -> dict[int, int]:
        out = {}
        for m in self._settled():
            if m.get("result") in ("yes", "no") and m.get("close_time"):
                closed = datetime.fromisoformat(m["close_time"].replace("Z", "+00:00"))
                out[round(closed.timestamp())] = 1 if m["result"] == "yes" else -1
        return out

    def chance(self, mark: int, ticker: str, now: float, left: float) -> float | None:
        """The chance of YES, or None when an hour of prices is not there yet."""
        second = int(now)
        closes = self.prices.closes(second, HOUR + 5)
        if closes is None:
            return None
        open_ts = round((now + left) / WINDOW) * WINDOW - WINDOW
        values = inputs(second, open_ts, closes, list(self._quotes[ticker]), self._results())
        return chance_of_yes(self._forecast["minutes_left"][str(mark)], values)

    def evaluate(self, snapshot: MarketSnapshot, held: int, now: float | None = None) -> Step:
        """Called every cycle for the open window. ``held``: contracts already bought in it."""
        now = time.time() if now is None else now
        ticker, book = snapshot.market_ticker, snapshot.orderbook
        left = snapshot.time_to_expiry_seconds
        if book.best_yes_bid is None or book.best_yes_ask is None:
            return self._stop(ticker, "no quotes on both sides")
        bid, ask = float(book.best_yes_bid), float(book.best_yes_ask)
        if ticker not in self._quotes:
            self._quotes = {ticker: deque(maxlen=120)}  # one market at a time: drop the last one
            self._looked = {ticker: set()}
            self._waiting = {}
        self._quotes[ticker].append((now, bid, ask))

        if held:
            self._waiting.pop(ticker, None)
            return Step(note="bought: held to the end")
        if snapshot.spot_source != "primary":
            return self._stop(ticker, "main price feed is down")

        waiting = self._waiting.get(ticker)
        if waiting:
            side, since, mark = waiting
            if now - since < self._config.value_hold_wait_seconds:
                return Step(note=f"offer waiting on {side.upper()}")
            if now - since > LOOK_SECONDS:  # paused or held up meanwhile: too late to pay up
                return self._stop(ticker, "offer ran out")
            chance = self.chance(mark, ticker, now, left)
            wanted = chance is not None and worth_buying(
                chance, bid, ask, self._config.value_hold_margin, self._max_price
            )
            self._waiting.pop(ticker)
            if not wanted or wanted[0] != side:
                return Step(cancel=True, note="offer not taken and no longer worth it")
            return Step(
                [self._signal(snapshot, side, wanted[1], chance, maker=False)],
                cancel=True,
                note=f"paying the seller's price for {side.upper()}",
            )

        mark = next((m for m in self._marks if 0 <= 60 * m - left < LOOK_SECONDS), None)
        if mark is None or mark in self._looked[ticker]:
            return Step(note="waiting for the next look")
        self._looked[ticker].add(mark)
        chance = self.chance(mark, ticker, now, left)
        if chance is None:
            return Step(note="not an hour of prices yet: no forecast")
        wanted = worth_buying(chance, bid, ask, self._config.value_hold_margin, self._max_price)
        self.last_analysis = {
            "side": wanted[0] if wanted else "none",
            "model_prob": round(chance, 4),
            "implied_prob": round((bid + ask) / 2, 4),
            "net_edge": round(wanted[1], 4) if wanted else 0,
            "min_threshold": self._config.value_hold_margin,
            "passed": bool(wanted),
            "decision": f"BUY {wanted[0].upper()}" if wanted else "NO TRADE: not worth the price",
        }
        logger.info(
            "value_hold_look",
            ticker=ticker,
            minutes_left=mark,
            chance_yes=round(chance, 4),
            yes_bid=bid,
            yes_ask=ask,
            side=wanted[0] if wanted else None,
            net_edge=round(wanted[1], 4) if wanted else None,
        )
        if not wanted:
            return Step(note=f"{mark} minutes left: not worth the price")
        side, room = wanted
        self._waiting[ticker] = (side, now, mark)
        return Step(
            [self._signal(snapshot, side, room, chance, maker=True)],
            note=f"offering the buyer's price for {side.upper()}",
        )

    def _stop(self, ticker: str, why: str) -> Step:
        return Step(cancel=self._waiting.pop(ticker, None) is not None, note=why)

    def _signal(
        self, snapshot: MarketSnapshot, side: str, room: float, chance: float, *, maker: bool
    ) -> TradeSignal:
        book = snapshot.orderbook
        buyers, sellers = (
            (book.best_yes_bid, book.best_yes_ask)
            if side == "yes"
            else (book.best_no_bid, book.best_no_ask)
        )
        price = buyers if maker else sellers
        middle = float((book.best_yes_bid + book.best_yes_ask) / 2)
        return TradeSignal(
            market_ticker=snapshot.market_ticker,
            side=side,
            raw_edge=abs(chance - middle),
            net_edge=room,
            model_probability=chance,
            implied_probability=middle,
            confidence=chance if side == "yes" else 1 - chance,
            suggested_price_dollars=str(Decimal(price)),
            timestamp=datetime.now(timezone.utc),
            signal_type=TAG,
            post_only=maker,
        )
