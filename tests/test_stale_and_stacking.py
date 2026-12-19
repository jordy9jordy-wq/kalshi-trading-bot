"""Guards found in the Dec 19 paper run: frozen spot price and stacked entry orders."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from src.bot import TradingBot
from src.config import BinanceConfig, BotSettings, RiskConfig
from src.data.binance_feed import BinanceFeed
from src.data.data_hub import DataHub
from src.data.models import Orderbook, OrderbookLevel, TradeSignal
from src.execution.order_manager import OrderManager

TICKER = "KXBTC15M-TEST"


def _book() -> Orderbook:
    # YES bid 0.44, YES ask 0.48: a 0.45 buy rests
    return Orderbook(
        ticker=TICKER,
        yes_levels=[OrderbookLevel(price_dollars=Decimal("0.44"), quantity=50)],
        no_levels=[OrderbookLevel(price_dollars=Decimal("0.52"), quantity=30)],
        timestamp=datetime.now(UTC),
    )


def _signal(side: str = "yes", signal_type: str = "trend_continuation",
            ticker: str = TICKER) -> TradeSignal:
    return TradeSignal(
        market_ticker=ticker,
        side=side,
        action="buy",
        raw_edge=0.08,
        net_edge=0.06,
        model_probability=0.60,
        implied_probability=0.50,
        confidence=0.7,
        suggested_price_dollars="0.45",
        suggested_count=10,
        timestamp=datetime.now(UTC),
        signal_type=signal_type,
    )


@pytest.fixture
def manager(bot_settings: BotSettings) -> OrderManager:
    assert bot_settings.mode == "paper"
    return OrderManager(None, bot_settings)  # type: ignore[arg-type]


# --- one waiting entry per strategy per market side ---------------------------------


async def test_resting_entry_is_seen(manager):
    assert not manager.has_resting_entry(TICKER, "yes", "trend_continuation")
    order_id = await manager.submit(_signal(), 10, orderbook=_book())
    assert manager.get_order(order_id).status == "active"
    assert manager.has_resting_entry(TICKER, "yes", "trend_continuation")


async def test_resting_entry_is_per_side_strategy_and_market(manager):
    await manager.submit(_signal(), 10, orderbook=_book())
    assert not manager.has_resting_entry(TICKER, "no", "trend_continuation")
    assert not manager.has_resting_entry(TICKER, "yes", "directional")
    assert not manager.has_resting_entry("KXBTC15M-OTHER", "yes", "trend_continuation")


async def test_resting_entry_clears_on_fill_and_cancel(manager):
    first = await manager.submit(_signal(), 10, orderbook=_book())
    await manager.cancel(first)
    assert not manager.has_resting_entry(TICKER, "yes", "trend_continuation")

    await manager.submit(_signal(), 10, orderbook=_book())
    seller = Orderbook(
        ticker=TICKER,
        yes_levels=[OrderbookLevel(price_dollars=Decimal("0.44"), quantity=50)],
        no_levels=[OrderbookLevel(price_dollars=Decimal("0.55"), quantity=30)],
        timestamp=datetime.now(UTC),
    )
    filled = await manager.check_resting_fills({TICKER: seller})
    assert len(filled) == 1
    assert not manager.has_resting_entry(TICKER, "yes", "trend_continuation")


# --- stale spot price ---------------------------------------------------------------


def _fake_bot(limit: float) -> SimpleNamespace:
    return SimpleNamespace(
        _settings=SimpleNamespace(risk=RiskConfig(max_spot_age_seconds=limit)),
        _last_stale_warning=0.0,
    )


@pytest.mark.parametrize(
    ("age", "limit", "stale"),
    [
        (None, 20, False),   # unknown age: do not block
        (3.0, 20, False),
        (20.0, 20, False),
        (20.1, 20, True),
        (16000.0, 20, True),  # the Dec 19 case: hours-old price after sleep
        (16000.0, 0, False),  # 0 switches the guard off
    ],
)
def test_spot_is_stale(sample_snapshot, age, limit, stale):
    snap = sample_snapshot.model_copy(update={"spot_age_seconds": age})
    assert TradingBot._spot_is_stale(_fake_bot(limit), snap) is stale


def test_stale_guard_is_on_by_default(bot_settings):
    assert bot_settings.risk.max_spot_age_seconds > 0


def _coinbase_msg(price: str) -> str:
    return json.dumps({"type": "ticker", "price": price, "last_size": "0.1"})


def test_feed_age_follows_trade_time():
    feed = BinanceFeed(BinanceConfig(ws_url="wss://ws-feed.exchange.coinbase.com"))
    assert feed.seconds_since_last_tick is None
    feed._handle_message(_coinbase_msg("47000"))
    assert feed.seconds_since_last_tick < 1.0
    feed._last_tick_received = time.time() - 300
    # Non-price messages do not make the price look fresh
    feed._handle_message(json.dumps({"type": "subscriptions"}))
    assert feed.seconds_since_last_tick == pytest.approx(300, abs=2)


def test_resent_old_trade_is_not_fresh():
    """Dec 19: Coinbase halted BTC-USD and resent its last trade on every reconnect."""
    feed = BinanceFeed(BinanceConfig(ws_url="wss://ws-feed.exchange.coinbase.com"))
    old = datetime.fromtimestamp(time.time() - 6000, UTC).isoformat().replace("+00:00", "Z")
    feed._handle_message(
        json.dumps({"type": "ticker", "price": "47159.99", "last_size": "0.1", "time": old})
    )
    assert feed.seconds_since_last_tick == pytest.approx(6000, abs=2)


def test_trade_time_in_the_future_is_capped_at_now():
    feed = BinanceFeed(BinanceConfig(ws_url="wss://ws-feed.exchange.coinbase.com"))
    ahead = datetime.fromtimestamp(time.time() + 120, UTC).isoformat().replace("+00:00", "Z")
    feed._handle_message(
        json.dumps({"type": "ticker", "price": "47000", "last_size": "0.1", "time": ahead})
    )
    assert feed.seconds_since_last_tick < 1.0


async def test_feed_reconnects_when_socket_goes_silent(monkeypatch):
    """A socket that stays open but sends nothing is dropped and reopened."""
    connects = 0

    class SilentSocket:
        async def __aenter__(self):
            nonlocal connects
            connects += 1
            return self

        async def __aexit__(self, *exc):
            return False

        async def send(self, _msg):
            return None

        async def recv(self):
            await asyncio.sleep(3600)

    monkeypatch.setattr("src.data.binance_feed.websockets.connect", lambda *a, **k: SilentSocket())
    monkeypatch.setattr(BinanceFeed, "SILENCE_RECONNECT_SECONDS", 0.05)
    monkeypatch.setattr(BinanceFeed, "RECONNECT_DELAYS", [0.01])

    feed = BinanceFeed(BinanceConfig(ws_url="wss://ws-feed.exchange.coinbase.com"))
    await feed.connect()
    await asyncio.sleep(0.4)
    feed._running = False
    feed._task.cancel()
    assert connects >= 2


# --- fallback to the secondary exchange ---------------------------------------------


def _feed(age: float | None, price: str | None = "47000") -> SimpleNamespace:
    return SimpleNamespace(
        seconds_since_last_tick=age,
        latest_price=Decimal(price) if price else None,
    )


def _hub(primary, secondary, limit: float = 20.0) -> DataHub:
    return DataHub(
        None,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        feeds={"BTC": primary},
        scanners={},
        secondary_feeds={"BTC": secondary} if secondary else None,
        max_spot_age_seconds=limit,
    )


def test_fresh_primary_is_used():
    primary, backup = _feed(2.0), _feed(1.0)
    assert _hub(primary, backup)._spot_feed("BTC") == (primary, "primary")


def test_frozen_primary_falls_back_to_fresh_secondary():
    primary, backup = _feed(6000.0, "47159.99"), _feed(1.0, "46852")
    assert _hub(primary, backup)._spot_feed("BTC") == (backup, "secondary")


def test_returns_to_primary_when_it_trades_again():
    primary, backup = _feed(6000.0), _feed(1.0)
    hub = _hub(primary, backup)
    assert hub._spot_feed("BTC")[1] == "secondary"
    primary.seconds_since_last_tick = 0.5
    assert hub._spot_feed("BTC") == (primary, "primary")


@pytest.mark.parametrize(
    "backup",
    [None, _feed(500.0), _feed(None), _feed(1.0, price=None)],
    ids=["no backup", "backup stale too", "backup never ticked", "backup has no price"],
)
def test_no_usable_backup_keeps_stale_primary(backup):
    # The stale guard in the strategy cycle then skips the prediction
    primary = _feed(6000.0)
    assert _hub(primary, backup)._spot_feed("BTC") == (primary, "primary")


def test_fallback_off_when_limit_is_zero():
    primary, backup = _feed(6000.0), _feed(1.0)
    assert _hub(primary, backup, limit=0)._spot_feed("BTC") == (primary, "primary")


def test_snapshot_says_which_exchange(sample_snapshot):
    assert sample_snapshot.spot_source == "primary"
