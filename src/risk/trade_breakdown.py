"""Diagnostic splits of closed trades: with or against the recent move, and
by time of day.

These are read-only reports. They never change sizing or entries. The point is
to answer, from the bot's own trades after fees, questions such as "do bets
against the last 15 minutes of price action lose more than bets with it?"
"""

from __future__ import annotations

import bisect
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

MOVE_WITH = "with the move"
MOVE_AGAINST = "against the move"
MOVE_FLAT = "flat (no clear move)"
MOVE_UNKNOWN = "no price history"

CENTRAL = ZoneInfo("America/Chicago")

# Session buckets in US Central time: (label, start, end), end exclusive.
SESSION_BUCKETS: tuple[tuple[str, time, time], ...] = (
    ("00:00-04:00 CT London open", time(0, 0), time(4, 0)),
    ("04:00-07:00 CT quiet", time(4, 0), time(7, 0)),
    ("07:00-08:30 CT US pre-market", time(7, 0), time(8, 30)),
    ("08:30-11:00 CT US morning", time(8, 30), time(11, 0)),
    ("11:00-15:00 CT US midday", time(11, 0), time(15, 0)),
    ("15:00-18:00 CT US close", time(15, 0), time(18, 0)),
    ("18:00-24:00 CT Asia open", time(18, 0), time(23, 59, 59, 999999)),
)


@dataclass(frozen=True)
class ClosedTrade:
    """The fields of a closed trade row that the breakdowns need."""

    market_ticker: str
    side: str  # "yes" (bet up) or "no" (bet down)
    entry_time: datetime
    pnl_dollars: float
    strategy_tag: str = "directional"


class PriceHistory:
    """Spot prices over time for one asset, with a tolerant "price at" lookup."""

    def __init__(self, points: Iterable[tuple[datetime, float]]):
        ordered = sorted(points, key=lambda p: p[0])
        self._times = [p[0] for p in ordered]
        self._prices = [p[1] for p in ordered]

    def __len__(self) -> int:
        return len(self._times)

    def price_at(self, when: datetime, max_gap_seconds: float = 90.0) -> float | None:
        """Latest price at or before ``when``, or None if it is older than the gap."""
        idx = bisect.bisect_right(self._times, when) - 1
        if idx < 0:
            return None
        if (when - self._times[idx]).total_seconds() > max_gap_seconds:
            return None
        return self._prices[idx]


def classify_move(
    side: str,
    price_before: float | None,
    price_at_entry: float | None,
    flat_threshold: float = 0.0005,
) -> str:
    """Label a trade by whether it bet with or against the preceding move.

    ``flat_threshold`` is the fractional move (0.0005 = 0.05%) below which the
    preceding window counts as flat.
    """
    if not price_before or not price_at_entry or price_before <= 0:
        return MOVE_UNKNOWN
    change = price_at_entry / price_before - 1.0
    if abs(change) < flat_threshold:
        return MOVE_FLAT
    moved_up = change > 0
    bet_up = side.lower() == "yes"
    return MOVE_WITH if moved_up == bet_up else MOVE_AGAINST


def label_by_move(
    trades: Sequence[ClosedTrade],
    history_by_asset: dict[str, PriceHistory],
    asset_of: Callable[[str], str],
    lookback_minutes: float = 15.0,
    flat_threshold: float = 0.0005,
) -> list[tuple[str, float]]:
    """``(label, pnl)`` rows splitting trades into with / against the prior move."""
    rows: list[tuple[str, float]] = []
    lookback = timedelta(minutes=lookback_minutes)
    for trade in trades:
        history = history_by_asset.get(asset_of(trade.market_ticker))
        if history is None:
            rows.append((MOVE_UNKNOWN, trade.pnl_dollars))
            continue
        label = classify_move(
            trade.side,
            history.price_at(trade.entry_time - lookback),
            history.price_at(trade.entry_time),
            flat_threshold,
        )
        rows.append((label, trade.pnl_dollars))
    return rows


def session_bucket(when: datetime) -> str:
    """Session label (US Central time) for a timezone-aware timestamp."""
    local = when.astimezone(CENTRAL).time()
    for label, start, end in SESSION_BUCKETS:
        if start <= local < end:
            return label
    return SESSION_BUCKETS[-1][0]


def label_by_session(trades: Sequence[ClosedTrade]) -> list[tuple[str, float]]:
    """``(label, pnl)`` rows splitting trades by the session they were entered in."""
    return [(session_bucket(t.entry_time), t.pnl_dollars) for t in trades]
