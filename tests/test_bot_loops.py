"""Runs the bot's own loops against fake markets and a real (temporary) database.

These cover the wiring in ``src/bot.py`` that unit tests of the parts cannot
see: which trades reach the database, what fees they carry, and how a closed
market is settled.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.config import load_settings
from src.data.kalshi_client import KalshiRestClient
from src.data.models import MarketSnapshot, Orderbook, OrderbookLevel, TradeSignal
from src.strategy.edge_detector import EdgeDetector

TICKER = "KXBTC15M-26DEC221215-15"
real_sleep = asyncio.sleep


def _snapshot(
    yes_bid: str = "0.44", no_bid: str = "0.54", *, tte: float = 600.0, qty: int = 500
) -> MarketSnapshot:
    now = datetime.now(timezone.utc)
    book = Orderbook(
        ticker=TICKER,
        yes_levels=[OrderbookLevel(price_dollars=Decimal(yes_bid), quantity=qty)],
        no_levels=[OrderbookLevel(price_dollars=Decimal(no_bid), quantity=qty)],
        timestamp=now,
    )
    return MarketSnapshot(
        timestamp=now,
        market_ticker=TICKER,
        spot_price=Decimal("88000"),
        spot_age_seconds=0.5,
        orderbook=book,
        implied_yes_prob=book.implied_yes_prob,
        spread=book.spread,
        strike_price=Decimal("87950"),
        time_to_expiry_seconds=tte,
        time_elapsed_seconds=900.0 - tte,
        volume=1000,
    )


def _buy(price: str, side: str = "yes", *, post_only: bool | None = None) -> TradeSignal:
    return TradeSignal(
        market_ticker=TICKER,
        side=side,
        action="buy",
        raw_edge=0.08,
        net_edge=0.06,
        model_probability=0.6,
        implied_probability=0.45,
        confidence=0.9,
        suggested_price_dollars=price,
        timestamp=datetime.now(timezone.utc),
        signal_type="directional",
        post_only=post_only,
    )


@pytest.fixture
async def bot(tmp_path, monkeypatch):
    from src import bot as bot_module

    monkeypatch.setattr(bot_module, "KalshiAuth", MagicMock())
    settings = load_settings("config/settings.yaml")
    settings.mode = "paper"
    settings.database.path = str(tmp_path / "bot.db")
    settings.dashboard.enabled = False
    settings.scorecard.enabled = False
    b = bot_module.TradingBot(settings)
    b._data_hub.get_snapshot = AsyncMock(return_value=_snapshot())
    b._kalshi_rest.get_market_result = AsyncMock(return_value=None)
    await b._db.connect()
    yield b
    for task in b._pending_settlements.values():
        task.cancel()
    await b._db.close()


async def _run_monitor_once(bot, monkeypatch) -> None:
    """One pass of the position monitor, then any settlement it started."""
    calls = 0

    async def fake_sleep(seconds: float) -> None:
        nonlocal calls
        if seconds == 10:
            calls += 1
            bot._running = calls == 1
        await real_sleep(0)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    bot._running = True
    await bot._position_monitor_loop()
    await asyncio.gather(*bot._pending_settlements.values())
    await bot._db.flush()
    monkeypatch.setattr(asyncio, "sleep", real_sleep)


async def _trades(bot) -> list[dict]:
    await bot._db.flush()
    cursor = await bot._db._db.execute(
        "SELECT action, side, count, price_dollars, fees_dollars, pnl_dollars, won "
        "FROM trades ORDER BY id"
    )
    names = [c[0] for c in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in await cursor.fetchall()]


async def _open(bot, price: str = "0.46", count: int = 100, side: str = "yes"):
    """Buy ``count`` right away (taker) through the bot's own bookkeeping."""
    order_id = await bot._order_manager.submit(_buy(price, side, post_only=False), count)
    state = bot._order_manager.get_order(order_id)
    filled = bot._position_tracker.update_on_fill(state)
    await bot._book_entry_fill(
        state, filled, is_maker=False, strike_price=Decimal("87950"), market_volume=1
    )
    return bot._position_tracker.get_position(TICKER)


def _taker_fee(count: int, price: float) -> Decimal:
    return EdgeDetector.compute_fee_dollars(count, price, is_maker=False)


async def _run_strategy_with(bot, signals: list[TradeSignal]) -> None:
    bot._signal_combiner.evaluate = MagicMock(return_value=signals)
    market = SimpleNamespace(
        ticker=TICKER, event_ticker="E", title="t", yes_sub_title="", volume=1000,
        close_time=datetime.now(timezone.utc) + timedelta(minutes=10),
        expiration_time=None, expected_expiration_time=None,
    )
    await bot._process_market(market)


# ---- entries ----


async def test_strategy_cycle_drops_entries_above_the_cap(bot):
    await _run_strategy_with(bot, [_buy("0.62")])
    assert bot._order_manager.get_active_orders() == []
    assert bot._position_tracker.position_count == 0
    assert await _trades(bot) == []


async def test_strategy_cycle_places_entries_at_or_below_the_cap(bot):
    await _run_strategy_with(bot, [_buy("0.62"), _buy("0.44")])
    assert [o.signal.suggested_price_dollars for o in bot._order_manager.get_active_orders()] == [
        "0.44"
    ]


async def test_resting_buy_that_fills_later_is_saved_as_a_buy(bot, monkeypatch):
    await _run_strategy_with(bot, [_buy("0.45")])
    [order] = bot._order_manager.get_active_orders()
    assert await _trades(bot) == []

    # A seller arrives at 45 cents (someone bids 55 for NO)
    bot._data_hub.get_snapshot = AsyncMock(return_value=_snapshot(no_bid="0.55"))
    await _run_monitor_once(bot, monkeypatch)

    [row] = await _trades(bot)
    assert (row["action"], row["count"]) == ("buy", order.filled_count)
    pos = bot._position_tracker.get_position(TICKER)
    assert pos.count == order.filled_count
    assert pos.strike_price == Decimal("87950")


async def test_partial_fills_add_only_the_new_contracts(bot):
    order_id = await bot._order_manager.submit(
        _buy("0.44"), 30, orderbook=_snapshot().orderbook
    )
    state = bot._order_manager.get_order(order_id)
    for total, new in ((10, 10), (25, 15), (25, 0), (30, 5)):
        state.filled_count = total
        assert bot._position_tracker.update_on_fill(state) == new
        assert bot._position_tracker.get_position(TICKER).count == total


# ---- exits ----


async def test_stop_loss_pays_the_taker_fee_and_is_booked_net(bot, monkeypatch):
    pos = await _open(bot, "0.46", 100)
    pos.entry_time -= timedelta(seconds=300)
    bot._data_hub.get_snapshot = AsyncMock(return_value=_snapshot("0.30", "0.68"))
    await _run_monitor_once(bot, monkeypatch)

    buy, sell = await _trades(bot)
    entry_fee, exit_fee = _taker_fee(100, 0.46), _taker_fee(100, 0.30)
    assert exit_fee > 0
    assert sell["action"] == "stop_loss"
    assert sell["fees_dollars"] == pytest.approx(float(exit_fee))
    assert sell["pnl_dollars"] == pytest.approx(-16.0 - float(entry_fee + exit_fee))
    assert bot._position_tracker.position_count == 0
    assert TICKER in bot._stop_loss_markets

    # The totals line up: fees are counted once each, on the row that paid them
    summary = await bot._db.get_pnl_summary(mode="paper", days=1)
    assert summary["trade_count"] == 1
    assert summary["total_pnl"] == pytest.approx(round(sell["pnl_dollars"], 2))
    assert summary["total_fees"] == pytest.approx(round(float(entry_fee + exit_fee), 2))
    assert buy["fees_dollars"] == pytest.approx(float(entry_fee))


async def test_exits_are_sent_as_taker_orders(bot):
    """Kalshi rejects a post_only order that crosses; an exit at the bid crosses."""
    await _open(bot)
    submit = AsyncMock(return_value=None)
    bot._order_manager.submit = submit
    booked = await bot._exit_position(
        TICKER, "0.55", _snapshot("0.55", "0.43"), action="t", event="t", label="t"
    )
    assert booked is None
    assert submit.await_args.args[0].post_only is False
    assert bot._position_tracker.get_position(TICKER).count == 100  # nothing sold


async def test_partly_filled_exit_books_only_what_sold(bot):
    pos = await _open(bot, "0.46", 100)
    entry_fee = pos.fees_paid
    order = SimpleNamespace(filled_count=40, applied_count=0, is_terminal=False)
    bot._order_manager.submit = AsyncMock(return_value="x")
    bot._order_manager.get_order = MagicMock(return_value=order)
    bot._order_manager.cancel = AsyncMock(return_value=True)

    await bot._exit_position(
        TICKER, "0.60", _snapshot("0.60", "0.38"), action="take_profit", event="t", label="t"
    )

    bot._order_manager.cancel.assert_awaited_once_with("x")
    sell = (await _trades(bot))[-1]
    expected = Decimal("0.14") * 40 - _taker_fee(40, 0.60) - entry_fee * 40 / 100
    assert sell["count"] == 40
    assert sell["pnl_dollars"] == pytest.approx(float(expected))
    assert pos.count == 60
    assert float(pos.fees_paid) == pytest.approx(float(entry_fee) * 0.6)


# ---- settlement ----


@pytest.mark.parametrize(("result", "won"), [("yes", True), ("no", False)])
async def test_settlement_uses_kalshis_result_not_the_spot_price(bot, monkeypatch, result, won):
    """Spot is above the strike in both cases; only Kalshi's result decides."""
    pos = await _open(bot, "0.46", 100)
    pos.entry_time -= timedelta(seconds=300)
    fee = pos.fees_paid
    # The last book of the closed market would trigger the stop-loss if used
    bot._data_hub.get_snapshot = AsyncMock(return_value=_snapshot("0.10", "0.88", tte=0.0))
    bot._kalshi_rest.get_market_result = AsyncMock(return_value=result)
    await _run_monitor_once(bot, monkeypatch)

    _, settle = await _trades(bot)
    assert settle["action"] == "settle"
    assert bool(settle["won"]) is won
    assert settle["fees_dollars"] == 0
    assert settle["pnl_dollars"] == pytest.approx((100 if won else 0) - 46 - float(fee))
    assert bot._position_tracker.position_count == 0


async def test_undecided_market_keeps_the_position_open(bot, monkeypatch):
    """No result yet (or no data at all) must not be booked as a total loss."""
    await _open(bot)
    bot._data_hub.get_snapshot = AsyncMock(return_value=None)
    await _run_monitor_once(bot, monkeypatch)
    assert [t["action"] for t in await _trades(bot)] == ["buy"]
    assert bot._position_tracker.get_position(TICKER) is not None

    bot._kalshi_rest.get_market_result = AsyncMock(return_value="yes")
    await _run_monitor_once(bot, monkeypatch)
    await _run_monitor_once(bot, monkeypatch)
    assert [t["action"] for t in await _trades(bot)] == ["buy", "settle"]


@pytest.mark.parametrize(
    ("market", "expected"),
    [
        ({"status": "determined", "result": "yes"}, "yes"),
        ({"status": "finalized", "result": "no"}, "no"),
        ({"status": "closed", "result": ""}, None),
        ({"status": "active"}, None),
    ],
)
async def test_market_result_reads_the_statuses_kalshi_really_sends(market, expected):
    client = KalshiRestClient.__new__(KalshiRestClient)
    client.get_market_raw = AsyncMock(return_value=market)
    assert await client.get_market_result("T") == expected


# ---- model wiring ----


async def test_chainlink_damping_ends_when_volatility_calms(bot, monkeypatch):
    bot._time_profiler = None
    for regime, expected in (("extreme", 0.25), ("normal", 1.0)):
        monkeypatch.setattr(type(bot._vol_tracker), "current_regime", regime)
        await _run_strategy_with(bot, [])
        assert bot._model._weight_multipliers["chainlink"] == expected
