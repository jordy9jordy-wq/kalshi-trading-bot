"""Feeds that die quietly, books that are wrong, and data that is older than it looks."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
import websockets

from src.data.binance_futures_feed import BinanceFuturesFeed
from src.data.chainlink_feed import ChainlinkFeed, ChainlinkReading
from src.data.data_hub import DataHub
from src.data.kalshi_client import KalshiRestClient
from src.data.kalshi_ws import KalshiWebSocket
from src.data.models import Orderbook, OrderbookLevel

TICKER = "KXBTC15M-26DEC221115-15"


def _book(yes: str, no: str) -> Orderbook:
    return Orderbook(
        ticker=TICKER,
        yes_levels=[OrderbookLevel(price_dollars=Decimal(yes), quantity=10)],
        no_levels=[OrderbookLevel(price_dollars=Decimal(no), quantity=10)],
        timestamp=datetime.now(timezone.utc),
    )


class FakeRest:
    def __init__(self, book: Orderbook | None):
        self.book = book
        self.calls = 0
        self.during_call = lambda: None

    async def get_orderbook(self, ticker: str) -> Orderbook:
        self.calls += 1
        self.during_call()
        if self.book is None:
            raise TimeoutError
        return self.book


def _hub(rest: FakeRest | None = None, **kwargs) -> DataHub:
    ws = KalshiWebSocket(SimpleNamespace(ws_url="ws://unused"), None)  # type: ignore[arg-type]
    kwargs.setdefault("feeds", {})
    return DataHub(rest, ws, scanners={}, **kwargs)  # type: ignore[arg-type]


def _ws_snapshot(hub: DataHub, yes: str, no: str) -> None:
    hub._on_orderbook_update(
        {
            "type": "orderbook_snapshot",
            "msg": {
                "market_ticker": TICKER,
                "yes_dollars_fp": [[yes, "10"]],
                "no_dollars_fp": [[no, "10"]],
            },
        }
    )


# --- which order book is trusted ----------------------------------------------------


async def test_slow_rest_book_never_replaces_a_live_one():
    rest = FakeRest(_book("0.70", "0.29"))
    hub = _hub(rest)
    rest.during_call = lambda: _ws_snapshot(hub, "0.60", "0.39")

    book = await hub._get_book(TICKER)

    assert book.best_yes_bid == Decimal("0.60")
    assert hub._orderbook_cache[TICKER].best_yes_bid == Decimal("0.60")


async def test_rest_book_is_refreshed_not_kept_forever():
    rest = FakeRest(_book("0.50", "0.49"))
    hub = _hub(rest)
    await hub._get_book(TICKER)
    await hub._get_book(TICKER)
    assert rest.calls == 1  # reused within the time limit

    book, _ = hub._rest_books[TICKER]
    hub._rest_books[TICKER] = (book, time.time() - hub.REST_BOOK_TTL_SECONDS - 1)
    await hub._get_book(TICKER)
    assert rest.calls == 2


async def test_crossed_book_is_not_used():
    rest = FakeRest(_book("0.60", "0.39"))
    hub = _hub(rest)
    _ws_snapshot(hub, "0.70", "0.41")  # a buyer and seller Kalshi would have matched
    assert (await hub._get_book(TICKER)).best_yes_bid == Decimal("0.60")

    rest.book = _book("0.70", "0.41")
    hub._rest_books.clear()
    book = await hub._get_book(TICKER)
    assert book.best_yes_bid is None and book.best_no_bid is None


async def test_silent_socket_means_the_book_is_fetched_again():
    rest = FakeRest(_book("0.40", "0.59"))
    hub = _hub(rest)
    _ws_snapshot(hub, "0.60", "0.39")
    assert (await hub._get_book(TICKER)).best_yes_bid == Decimal("0.60")

    hub._last_book_message = time.time() - hub.BOOK_SILENCE_SECONDS - 1
    assert (await hub._get_book(TICKER)).best_yes_bid == Decimal("0.40")


async def test_no_book_at_all_gives_an_empty_one():
    book = await _hub(FakeRest(None))._get_book(TICKER)
    assert book.best_yes_bid is None and book.implied_yes_prob is None


def _hub_with_market(rest: FakeRest, feed: SimpleNamespace, closes_in: float) -> DataHub:
    hub = _hub(rest, feeds={"BTC": feed})
    close = datetime.now(timezone.utc) + timedelta(seconds=closes_in)
    market = SimpleNamespace(
        close_time=close, expected_expiration_time=None, expiration_time=None,
        volume=1, yes_sub_title="",
    )  # fmt: skip
    hub._scanners = {"BTC": SimpleNamespace(active_markets={TICKER: market})}
    return hub


def _live_feed(price: str) -> SimpleNamespace:
    return SimpleNamespace(
        latest_price=Decimal(price), seconds_since_last_tick=0.1, get_prices_since=lambda _s: []
    )


async def test_price_is_read_after_a_slow_book_not_before():
    """The spot price must be from the same moment as the book it is compared with."""
    feed = _live_feed("100000")
    rest = FakeRest(_book("0.44", "0.54"))
    rest.during_call = lambda: setattr(feed, "latest_price", Decimal("99500"))
    snapshot = await _hub_with_market(rest, feed, 600).get_snapshot(TICKER)
    assert snapshot.spot_price == Decimal("99500")
    assert snapshot.orderbook.best_yes_bid == Decimal("0.44")


async def test_closed_market_is_not_fetched_again():
    """Waiting for a result must not slow down the exit checks of open positions."""
    rest = FakeRest(_book("0.44", "0.54"))
    snapshot = await _hub_with_market(rest, _live_feed("100000"), -5).get_snapshot(TICKER)
    assert rest.calls == 0
    assert snapshot.time_to_expiry_seconds == 0
    assert snapshot.orderbook.best_yes_bid is None


async def test_disconnect_drops_live_books():
    hub = _hub(FakeRest(None))
    _ws_snapshot(hub, "0.60", "0.39")
    hub._drop_ws_books()
    assert hub.latest_book(TICKER) is None


async def test_closed_markets_are_forgotten():
    hub = _hub(FakeRest(None))
    for i in range(5):
        await hub.subscribe_market(f"{TICKER}-{i}")
    assert len(hub._kalshi_ws._callbacks["orderbook_delta"]) == 1  # not one per market

    for i in range(4):
        await hub.forget_market(f"{TICKER}-{i}")
    assert [s["params"]["market_ticker"] for s in hub._kalshi_ws._subscriptions] == [
        f"{TICKER}-4"
    ]
    assert hub._ws_subscribed_tickers == {f"{TICKER}-4"}


# --- Kalshi socket -------------------------------------------------------------------


def _client(url: str) -> KalshiWebSocket:
    auth = SimpleNamespace(get_headers=lambda *_: {})
    ws = KalshiWebSocket(SimpleNamespace(ws_url=url), auth)  # type: ignore[arg-type]
    ws.RECONNECT_DELAYS = [0.01]
    return ws


async def _until(condition, timeout: float = 3.0) -> None:
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.01)


async def test_reconnects_after_the_server_closes_normally():
    connections = []

    async def handler(conn):
        connections.append(conn)
        if len(connections) == 1:
            await conn.close(1001)
        else:
            await conn.wait_closed()

    async with websockets.serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        client = _client(f"ws://127.0.0.1:{port}")
        dropped = []
        client.on_disconnect(lambda: dropped.append(True))
        await client.connect()
        await _until(lambda: len(connections) >= 2)
        assert dropped
        await client.close()


async def test_keeps_trying_when_the_first_connection_fails(monkeypatch):
    client = _client("ws://unused")
    attempts = []

    async def connect_ws():
        attempts.append(True)
        raise OSError("no network")

    monkeypatch.setattr(client, "_connect_ws", connect_ws)
    await client.connect()
    await _until(lambda: len(attempts) >= 3)
    await client.close()


async def test_missed_message_forces_a_fresh_book():
    first = [
        {"type": "orderbook_snapshot", "sid": 1, "seq": 1, "msg": {}},
        {"type": "ok", "sid": 1, "seq": 2, "msg": {}},
        {"type": "orderbook_delta", "sid": 1, "seq": 3, "msg": {}},
        {"type": "orderbook_delta", "sid": 1, "seq": 5, "msg": {}},  # 4 was lost
    ]
    connections = []

    async def handler(conn):
        connections.append(conn)
        if len(connections) == 1:
            for msg in first:
                await conn.send(json.dumps(msg))
        await conn.wait_closed()

    async with websockets.serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        client = _client(f"ws://127.0.0.1:{port}")
        await client.connect()
        await _until(lambda: len(connections) >= 2)
        await client.close()


def test_sequence_is_counted_per_subscription_across_message_types():
    client = _client("ws://unused")

    def missed(kind: str, sid: int, seq: int) -> bool:
        return client._missed_messages({"type": kind, "sid": sid, "seq": seq})

    assert not missed("orderbook_snapshot", 1, 1)
    assert not missed("ok", 1, 2)
    assert not missed("orderbook_delta", 1, 3)
    assert not missed("orderbook_delta", 2, 40)  # another subscription
    assert missed("orderbook_delta", 1, 6)
    assert not missed("orderbook_delta", 1, 7)  # reported once
    assert not client._missed_messages({"type": "subscribed", "msg": {}})


# --- Kalshi REST ---------------------------------------------------------------------


@pytest.mark.parametrize("method,expected_calls", [("GET", 3), ("POST", 1)])
async def test_timeout_repeats_reads_but_never_orders(monkeypatch, method, expected_calls):
    calls = []

    class Request:
        async def __aenter__(self):
            raise TimeoutError

        async def __aexit__(self, *_):
            return False

    client = KalshiRestClient(
        SimpleNamespace(base_url="http://unused", rate_limit_ms=0),  # type: ignore[arg-type]
        SimpleNamespace(get_headers=lambda *_: {}),  # type: ignore[arg-type]
    )
    client.RETRY_BACKOFF_BASE = 0.0
    client._session = SimpleNamespace(  # type: ignore[assignment]
        request=lambda *a, **k: calls.append(a) or Request()
    )
    with pytest.raises(TimeoutError):
        await client._request(method, "/markets")
    assert len(calls) == expected_calls


# --- spot feeds ----------------------------------------------------------------------


def _feed(age: float | None, price: str | None) -> SimpleNamespace:
    return SimpleNamespace(
        seconds_since_last_tick=age, latest_price=Decimal(price) if price else None
    )


def test_backup_is_used_when_the_main_feed_never_delivered():
    primary, backup = _feed(None, None), _feed(1.0, "47000")
    hub = _hub(feeds={"BTC": primary}, secondary_feeds={"BTC": backup})
    assert hub._spot_feed("BTC") == (backup, "secondary")


def test_old_backup_price_is_not_compared_with_a_live_one():
    hub = _hub()
    assert hub._is_fresh(_feed(5.0, "47000"))
    assert not hub._is_fresh(_feed(60.0, "47000"))
    assert not hub._is_fresh(_feed(None, None))
    assert not hub._is_fresh(None)


# --- Bybit ---------------------------------------------------------------------------


def _liquidation(side: str, age: float = 0.0) -> dict:
    ms = int((time.time() - age) * 1000)
    return {
        "topic": "allLiquidation.BTCUSDT",
        "data": [{"T": ms, "s": "BTCUSDT", "S": side, "v": "2", "p": "50000"}],
    }


def test_bybit_buy_means_a_long_was_liquidated():
    feed = BinanceFuturesFeed(["BTCUSDT"])
    feed._handle_msg(_liquidation("Buy"))
    assert feed.get_liquidation_stats_since("BTCUSDT", 300) == (100_000.0, 0.0)
    feed._handle_msg(_liquidation("Sell"))
    assert feed.get_liquidation_stats_since("BTCUSDT", 300) == (100_000.0, 100_000.0)


def test_liquidation_age_is_the_exchange_time():
    feed = BinanceFuturesFeed(["BTCUSDT"])
    feed._handle_msg(_liquidation("Buy", age=400))
    assert feed.get_liquidation_stats_since("BTCUSDT", 300) == (0.0, 0.0)


def test_predicted_funding_is_not_a_copy_of_current_funding():
    feed = BinanceFuturesFeed(["BTCUSDT"])
    feed._handle_msg(
        {"topic": "tickers.BTCUSDT", "data": {"symbol": "BTCUSDT", "fundingRate": "0.0003"}}
    )
    # A later partial update without the field leaves the value alone
    feed._handle_msg({"topic": "tickers.BTCUSDT", "data": {"symbol": "BTCUSDT"}})
    assert feed.get_funding_rate("BTCUSDT") == 0.0003
    assert feed.get_predicted_funding_rate("BTCUSDT") is None


# --- Chainlink -----------------------------------------------------------------------


def test_oracle_price_expires_when_polling_keeps_failing():
    feed = ChainlinkFeed("BTC")
    feed._latest_reading = ChainlinkReading(
        round_id=1, price=Decimal("47000"), started_at=0, updated_at=0, answered_in_round=1
    )
    feed._last_poll_time = time.time()
    assert feed.latest_price == Decimal("47000")
    feed._last_poll_time = time.time() - 120
    assert feed.latest_price is None
