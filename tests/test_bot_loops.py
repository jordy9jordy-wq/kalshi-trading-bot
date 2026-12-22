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
from src.data.kalshi_client import KalshiAPIError, KalshiRestClient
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
    bot._signal_combiners["BTC"].evaluate = MagicMock(return_value=signals)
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


async def test_old_settle_rows_do_not_count_the_entry_fee_twice(bot):
    """Settle rows saved before Dec 22 2026 repeat the fee that is on the buy row."""
    await _open(bot)
    await bot._db._db.execute(
        "INSERT INTO trades (order_id, market_ticker, side, action, count, price_dollars, "
        "fees_dollars, pnl_dollars, entry_time, exit_time, mode) SELECT 's', market_ticker, "
        "side, 'settle', count, 1, fees_dollars, 10, entry_time, entry_time, mode FROM trades"
    )
    summary = await bot._db.get_pnl_summary(mode="paper")
    assert summary["trade_count"] == 1
    assert summary["total_fees"] == pytest.approx(round(float(_taker_fee(100, 0.46)), 2))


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
    bot._order_manager.cancel_remainder = AsyncMock(return_value=40)

    await bot._exit_position(
        TICKER, "0.60", _snapshot("0.60", "0.38"), action="take_profit", event="t", label="t"
    )

    bot._order_manager.cancel_remainder.assert_awaited_once_with("x")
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
        monkeypatch.setattr(type(bot._vol_trackers["BTC"]), "current_regime", regime)
        await _run_strategy_with(bot, [])
        assert bot._model._weight_multipliers["chainlink"] == expected


async def test_each_asset_is_judged_by_its_own_volatility(bot):
    btc, eth = bot._vol_trackers["BTC"], bot._vol_trackers["ETH"]
    assert btc is not eth
    assert bot._signal_combiners["BTC"]._edge_detector._vol_tracker is btc
    assert bot._signal_combiners["ETH"]._edge_detector._vol_tracker is eth
    assert bot._combiner_for("KXETH15M-26DEC221215-15") is bot._signal_combiners["ETH"]


# ---- orders left waiting ----


async def _rest_buy(bot, price: str = "0.44", count: int = 20, **changes) -> None:
    signal = _buy(price).model_copy(update=changes)
    await bot._order_manager.submit(signal, count, orderbook=_snapshot().orderbook)
    assert bot._order_manager.get_active_orders()


async def test_waiting_orders_count_as_exposure(bot):
    await _rest_buy(bot, "0.40", 50)
    assert bot._order_manager.resting_exposure_dollars == Decimal("20.00")


async def test_exit_also_cancels_buys_still_waiting(bot):
    await _open(bot)
    await _rest_buy(bot)
    await bot._exit_position(
        TICKER, "0.30", _snapshot("0.30", "0.68"), action="stop_loss", event="t", label="t"
    )
    assert bot._order_manager.get_active_orders() == []


@pytest.mark.parametrize(("tte", "left"), [(29.0, 0), (45.0, 1)])
async def test_waiting_orders_are_pulled_before_the_close(bot, tte, left):
    await _rest_buy(bot)
    bot._data_hub.get_snapshot = AsyncMock(return_value=_snapshot(tte=tte))
    await bot._process_resting_orders()
    assert len(bot._order_manager.get_active_orders()) == left


@pytest.mark.parametrize("reason", ["paused", "asset off", "stale price"])
async def test_unwanted_orders_are_pulled_in_the_last_minute_too(bot, reason):
    """The strategy loop skips a market in its last minute; a seller is at our price."""
    await _rest_buy(bot)
    snap = _snapshot(no_bid="0.56", tte=45.0)
    if reason == "paused":
        bot._dashboard_state.trading_paused = True
        await bot._run_one_cycle()  # no scanner has a current market
        assert bot._order_manager.get_active_orders() == []
        await _rest_buy(bot)
    elif reason == "asset off":
        bot._dashboard_state.btc_disabled = True
    else:
        snap = snap.model_copy(update={"spot_age_seconds": 60.0})
    bot._data_hub.get_snapshot = AsyncMock(return_value=snap)
    await bot._process_resting_orders()
    assert bot._order_manager.get_active_orders() == []
    assert await _trades(bot) == []


async def test_reentry_is_blocked_before_the_exit_is_saved(bot):
    """The strategy loop can run while the exit is being written to the database."""
    await _open(bot)
    seen = []

    async def slow_write(_trade) -> None:
        seen.append((bot._position_tracker.position_count, TICKER in bot._take_profit_markets))

    bot._db.insert_trade = slow_write
    await bot._exit_position(
        TICKER, "0.60", _snapshot("0.60", "0.38"), action="take_profit", event="t", label="t"
    )
    assert seen == [(0, True)]


async def test_quote_does_not_push_out_a_waiting_entry(bot):
    await _rest_buy(bot, "0.44")
    await _run_strategy_with(
        bot, [_buy("0.45", "no").model_copy(update={"signal_type": "market_making"})]
    )
    [left] = bot._order_manager.get_active_orders()
    assert (left.signal.signal_type, left.signal.side) == ("directional", "yes")


async def test_quotes_do_not_pile_up(bot):
    """With one side above the 50 cent cap, nothing else cancels the other side's quote."""
    quotes = [
        _buy(price, side).model_copy(update={"signal_type": "market_making"})
        for price, side in (("0.44", "yes"), ("0.54", "no"))
    ]
    for _ in range(3):
        await _run_strategy_with(bot, quotes)
    assert len(bot._order_manager.get_active_orders()) == 1


async def test_quote_follows_the_price(bot):
    for price in ("0.44", "0.44", "0.42"):
        quote = _buy(price).model_copy(update={"signal_type": "market_making"})
        await _run_strategy_with(bot, [quote])
    waiting = bot._order_manager.get_active_orders()
    assert [o.signal.suggested_price_dollars for o in waiting] == ["0.42"]
    assert len(bot._order_manager._pending_orders) == 2  # the same price is left alone


async def test_order_that_is_not_placed_cancels_nothing(bot):
    await _rest_buy(bot, "0.44")
    bot._position_sizer.size = MagicMock(return_value=0)
    await _run_strategy_with(bot, [_buy("0.45", "no")])
    assert len(bot._order_manager.get_active_orders()) == 1


async def test_contracts_sold_during_the_cancel_are_booked(bot):
    """Live: Kalshi can fill an exit between its answer and our cancel."""
    await _open(bot)
    order_id = await bot._order_manager.submit(_buy("0.30"), 100, orderbook=_snapshot().orderbook)
    bot._order_manager._paper_mode = False
    bot._order_manager._client = MagicMock(
        cancel_order=AsyncMock(side_effect=KalshiAPIError(404, "gone")),
        get_order=AsyncMock(return_value={"fill_count": 100, "status": "executed"}),
    )
    assert await bot._order_manager.cancel_remainder(order_id) == 100
    assert bot._order_manager.get_order(order_id).is_terminal


async def test_closed_market_fills_nothing(bot, monkeypatch):
    await _rest_buy(bot)
    # The last book of a closed market still shows a seller at our price
    closed = _snapshot(no_bid="0.60", tte=0.0)
    bot._data_hub.get_snapshot = AsyncMock(return_value=closed)
    await _run_monitor_once(bot, monkeypatch)
    assert await _trades(bot) == []
    assert bot._order_manager.get_active_orders() == []


async def test_requote_leaves_other_strategies_orders_alone(bot):
    await _rest_buy(bot)
    await _rest_buy(bot, "0.43", signal_type="market_making")
    await bot._order_manager.cancel_market_orders(TICKER, signal_type="market_making")
    [left] = bot._order_manager.get_active_orders()
    assert left.signal.signal_type == "directional"


async def test_paper_order_ids_are_unique_across_restarts(bot):
    ids = {await bot._order_manager.submit(_buy("0.44"), 5) for _ in range(3)}
    assert len(ids) == 3
    assert not ids & {"paper-1", "paper-2", "paper-3"}


# ---- switched off from the dashboard ----


@pytest.mark.parametrize("switch", ["trading_paused", "btc_disabled"])
async def test_switched_off_means_no_entries_but_still_recording(bot, switch):
    await _rest_buy(bot)
    setattr(bot._dashboard_state, switch, True)
    await _run_strategy_with(bot, [_buy("0.44")])
    assert bot._order_manager.get_active_orders() == []
    bot._signal_combiners["BTC"].evaluate.assert_not_called()

    await bot._db.flush()
    for table in ("ticks", "predictions"):
        cursor = await bot._db._db.execute(f"SELECT COUNT(*) FROM {table}")
        assert (await cursor.fetchone())[0] == 1, table


# ---- restarts ----


async def test_restart_remembers_todays_losses(bot, monkeypatch):
    pos = await _open(bot, "0.46", 100)
    pos.entry_time -= timedelta(seconds=300)
    bot._data_hub.get_snapshot = AsyncMock(return_value=_snapshot("0.30", "0.68"))
    await _run_monitor_once(bot, monkeypatch)
    before = bot._risk_manager
    assert before.daily_pnl < 0

    bot._risk_manager = type(before)(bot._settings.risk)
    assert bot._risk_manager.daily_pnl == 0
    await bot._restore_risk_state(bot._risk_manager, "paper")
    assert float(bot._risk_manager.daily_pnl) == pytest.approx(float(before.daily_pnl))
    assert bot._risk_manager.consecutive_losses == 1
    assert bot._risk_manager.trades_today == 1

    # Live and paper results are kept apart
    await bot._restore_risk_state(bot._risk_manager, "live")
    assert bot._risk_manager.daily_pnl == 0


async def test_mode_switch_keeps_the_new_modes_losses(bot):
    """Switching away and back must not hand out a fresh daily loss limit."""
    await _open(bot)
    await bot._exit_position(
        TICKER, "0.30", _snapshot("0.30", "0.68"), action="stop_loss", event="t", label="t"
    )
    lost = bot._risk_manager.daily_pnl
    assert (await bot.switch_mode("live"))["mode"] == "live"
    assert bot._risk_manager.daily_pnl == 0
    assert (await bot.switch_mode("paper"))["mode"] == "paper"
    assert float(bot._risk_manager.daily_pnl) == pytest.approx(float(lost))
