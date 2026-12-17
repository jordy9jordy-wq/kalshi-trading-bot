"""Turn Kalshi settled-market payloads into rows for the ``outcomes`` table."""

from __future__ import annotations

from datetime import datetime

SETTLED_STATUSES = {"settled", "finalized", "determined"}
BINARY_RESULTS = {"yes", "no"}


def _to_float(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _to_datetime(value: object) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def parse_market_outcome(market: dict) -> dict | None:
    """Build ``Database.insert_outcome`` kwargs from a Kalshi market dict.

    Returns None while the market has no final result yet. A market that
    settled without a yes/no answer (voided, scalar) is still returned with
    its raw result so it is recorded once and never polled again; training
    code only uses ``yes``/``no`` rows.

    For the 15-minute series ``floor_strike`` is the price to beat (the
    reference price at the window's open) and ``expiration_value`` is the
    settlement index value, so they fill the open/close price columns.
    """
    ticker = market.get("ticker")
    if not ticker:
        return None
    result = (market.get("result") or "").strip().lower()
    status = (market.get("status") or "").strip().lower()
    if result not in BINARY_RESULTS:
        if not (status in SETTLED_STATUSES and result):
            return None
    return {
        "market_ticker": ticker,
        "btc_open": _to_float(market.get("floor_strike")),
        "btc_close": _to_float(market.get("expiration_value")),
        "result": result,
        "settlement_time": _to_datetime(market.get("close_time")),
    }
