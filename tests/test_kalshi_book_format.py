"""Kalshi's current book format: *_fp keys, fractional sizes, worst price first."""

from __future__ import annotations

from decimal import Decimal

import pytest

from src.data.data_hub import DataHub
from src.data.kalshi_client import KalshiRestClient
from src.data.models import Orderbook, parse_book_levels

TICKER = "KXBTC15M-TEST"
YES = [["0.0010", "3848328.29"], ["0.2200", "4693.19"]]
NO = [["0.0010", "4007401.05"], ["0.7700", "12030.01"]]


def _hub() -> DataHub:
    hub = DataHub.__new__(DataHub)
    hub._last_book_message = 0.0
    hub._orderbook_cache = {}
    return hub


def _send(hub: DataHub, msg_type: str, seq: int, **payload) -> None:
    hub._on_orderbook_update(
        {"type": msg_type, "seq": seq, "msg": {"market_ticker": TICKER, **payload}}
    )


def _snapshot(hub: DataHub, seq: int, yes: list, no: list) -> None:
    _send(hub, "orderbook_snapshot", seq, yes_dollars_fp=yes, no_dollars_fp=no)


@pytest.mark.parametrize(
    "book",
    [
        {"yes_dollars_fp": YES},
        {"yes_dollars": YES},
        {"yes": [[0.1, 3848328.29], [22, 4693.19]]},
        {"yes_dollars_fp": YES[::-1]},
    ],
)
def test_best_bid_comes_first_in_every_format(book):
    levels = parse_book_levels(book, "yes")
    assert levels[0].price_dollars == Decimal("0.22")
    assert levels[0].quantity == 4693.19


def test_empty_or_null_side():
    assert parse_book_levels({"yes_dollars_fp": None}, "yes") == []
    assert parse_book_levels({}, "no") == []


async def test_rest_orderbook_fp():
    client = KalshiRestClient.__new__(KalshiRestClient)

    async def request(*_args, **_kwargs):
        return {"orderbook_fp": {"yes_dollars": YES, "no_dollars": NO}}

    client._request = request
    book = await client.get_orderbook(TICKER)
    assert book.best_yes_bid == Decimal("0.22")
    assert book.best_yes_ask == Decimal("0.23")
    assert book.implied_yes_prob == Decimal("0.225")


def test_market_volume_fp():
    market = KalshiRestClient._parse_market({"ticker": TICKER, "volume_fp": "1659524.93"})
    assert market.volume == 1659524


def test_websocket_snapshot_and_fractional_deltas():
    hub = _hub()
    _snapshot(hub, 1, YES, NO)
    book: Orderbook = hub._orderbook_cache[TICKER]
    assert book.implied_yes_prob == Decimal("0.225")

    _send(hub, "orderbook_delta", 2, side="yes", price_dollars="0.2200", delta_fp="-4693.19")
    _send(hub, "orderbook_delta", 3, side="yes", price_dollars="0.2100", delta_fp="10.5")
    assert book.best_yes_bid == Decimal("0.21")
    assert book.yes_levels[0].quantity == 10.5


def test_snapshot_after_reconnect_restarts_the_sequence():
    hub = _hub()
    _snapshot(hub, 500, YES, NO)
    _snapshot(hub, 1, [["0.6000", "5"]], [["0.3900", "5"]])
    _send(hub, "orderbook_delta", 2, side="yes", price_dollars="0.6050", delta_fp="1")
    assert hub._orderbook_cache[TICKER].best_yes_bid == Decimal("0.605")
