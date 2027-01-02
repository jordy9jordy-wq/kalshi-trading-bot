"""Strategy two: the forecast's inputs, the rule, its orders and its place in the bot."""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest

from src.config import RiskConfig, StrategyConfig, load_settings
from src.data.models import MarketSnapshot, Orderbook, OrderbookLevel, PriceTick
from src.execution.position_tracker import HELD_TO_THE_END
from src.risk.position_sizer import PositionSizer
from src.risk.risk_manager import RiskManager
from src.strategy import value_hold as v

FILE = "config/settings.strategy2.yaml"
TICKER = "KXBTC15M-26DEC311215-15"
OPEN = 1_798_740_000  # 12:00 PM UTC, Dec 31 2026
ALWAYS_60 = {"cols": ["k_logit"], "mean": [0.0], "scale": [1.0], "coef": [0.0], "intercept": 0.405}


def _book(yes_bid: str = "0.40", no_bid: str = "0.58", size: float = 500) -> Orderbook:
    return Orderbook(
        ticker=TICKER,
        yes_levels=[OrderbookLevel(price_dollars=Decimal(yes_bid), quantity=size)],
        no_levels=[OrderbookLevel(price_dollars=Decimal(no_bid), quantity=size)],
        timestamp=datetime.now(timezone.utc),
    )


def _snapshot(left: float, book: Orderbook | None = None, source: str = "primary") -> MarketSnapshot:
    return MarketSnapshot(
        timestamp=datetime.now(timezone.utc),
        market_ticker=TICKER,
        spot_price=Decimal("90000"),
        spot_prices_1min=[], spot_prices_5min=[], volumes_1min=[],
        orderbook=book or _book(),
        implied_yes_prob=Decimal("0.41"),
        time_to_expiry_seconds=left,
        volume=1000,
        spot_source=source,
    )  # fmt: skip


TAPE = [
    (OPEN - 3900 + k + 0.5, round(float(p), 2))
    for k, p in enumerate(90000 + np.cumsum(np.random.default_rng(1).normal(0, 2, 4800)))
]
LAST = [{"result": "yes", "close_time": datetime.fromtimestamp(OPEN, timezone.utc).isoformat()}]


def _tick(at: float, price: float | str) -> PriceTick:
    return PriceTick(
        price=Decimal(str(price)), volume=Decimal("1"),
        timestamp=datetime.fromtimestamp(at, timezone.utc),
    )  # fmt: skip


def _strategy(cap: float = 0.50, hours: bool = True, **config) -> v.ValueHold:
    s = v.ValueHold(
        StrategyConfig(profile="value_hold", **config),
        cap,
        settled=lambda: LAST,
        forecast={"minutes_left": {"10": {"parts": [ALWAYS_60]}, "7": {"parts": [ALWAYS_60]}}},
    )
    s.tape = TAPE if hours else []
    return s


def _live(s: v.ValueHold, now: float, hole: tuple[float, float] = (0, 0)) -> None:
    """The feeds up to ``now``: every trade, and Kalshi's quote every 5 seconds of the window."""
    before = s.prices.newest
    t = max(math.floor(before), OPEN)
    for at, price in s.tape:
        if before < at <= now and not hole[0] <= at < hole[1]:
            while t < at:
                s.see(_snapshot(OPEN + 900 - t), now=t)
                t += 5
            s.prices.add(_tick(at, price))


def _at(s: v.ValueHold, left: float, held: int = 0, clock: float = 0, **kw) -> v.Step:
    """One cycle with ``left`` seconds to go, on a computer whose clock is ``clock`` ahead."""
    now = OPEN + 900 - left
    _live(s, now)
    return s.evaluate(_snapshot(left - clock, **kw), held, now=now + clock)


# ---- the rule ----


@pytest.mark.parametrize(
    "chance, bid, ask, expected",
    [
        (0.60, 0.40, 0.42, "yes"),
        (0.42, 0.40, 0.42, None),  # worth its price, no room for the fee and 2 cents
        (0.455, 0.40, 0.42, None),  # 3.5 cents above the price, 1.8 after the fee
        (0.45, 0.58, 0.60, "no"),
        (0.75, 0.55, 0.57, None),  # a bargain, but above 50 cents
        (0.60, 0.40, 1.00, None),
    ],
)
def test_worth_buying(chance, bid, ask, expected):
    got = v.worth_buying(chance, bid, ask, margin=0.02, cap=0.50)
    assert (got[0] if got else None) == expected


@pytest.mark.parametrize(
    "chance, bid, ask, expected",
    [
        (0.75, 0.55, 0.57, "yes"),  # the favorite, cheaper than it is worth
        (0.25, 0.43, 0.45, "no"),
        (0.60, 0.40, 0.42, None),  # cheap, but against the market
        (0.40, 0.55, 0.57, None),
        (0.60, 0.49, 0.51, None),  # no favorite
        (0.95, 0.80, 0.82, None),  # above the price limit
        (0.99, 0.78, 0.80, "yes"),  # at the limit
    ],
)
def test_with_the_market_only(chance, bid, ask, expected):
    got = v.worth_buying(chance, bid, ask, 0.02, 0.80, favorite_only=True)
    assert (got[0] if got else None) == expected


def test_pays_at_once_and_asks_only_one_time():
    s = _strategy(value_hold_wait_seconds=0)
    (signal,) = _at(s, 598).signals
    assert not signal.post_only and signal.suggested_price_dollars == "0.42"
    step = _at(s, 595)  # nothing bought: the seller was gone
    assert not step.signals and "gone" in step.note
    s = _strategy(value_hold_wait_seconds=0)
    assert _at(s, 598).signals
    assert _at(s, 595, held=10).signals  # too few were on sale: the rest
    assert not _at(s, 592, held=40).signals


def test_the_switch_reaches_the_decision():
    assert _at(_strategy(), 600).signals  # the forecast says 60, the price 41: a buy
    step = _at(_strategy(value_hold_favorite_only=True), 600)
    assert not step.signals and "not worth" in step.note


def test_room_is_after_the_taker_fee():
    side, room = v.worth_buying(0.60, 0.40, 0.42, 0.02, 0.50)
    assert side == "yes" and room == pytest.approx(0.18 - 0.07 * 0.42 * 0.58, abs=1e-6)


# ---- the prices ----


def test_quiet_seconds_keep_the_last_price_and_holes_stop_the_forecast():
    p = v.SecondPrices()
    for second, price in ((100, 1), (100.9, 2), (103, 3)):
        p.add(_tick(second, price))
    prices, quiet = p.closes(105, 5)
    assert (prices.tolist(), quiet.tolist()) == ([2, 2, 2, 3, 3], [0, 1, 2, 0, 1])
    assert p.closes(105, 6) is None  # nothing known at second 99

    quiet = np.zeros(400, int)
    assert v.no_holes(quiet, 100)
    quiet[200] = v.MAX_HOLE_SECONDS
    assert v.no_holes(quiet, 100)
    quiet[200] += 1
    assert not v.no_holes(quiet, 100)
    quiet[:] = 0
    quiet[90] = v.MAX_HOLE_BEFORE_OPEN + 1  # the minute that sets the line is stricter
    assert not v.no_holes(quiet, 100) and v.no_holes(quiet, 80)


def test_nothing_at_or_after_the_moment_is_used():
    s = _strategy()
    _live(s, OPEN + 300)
    before, _ = s.prices.closes(OPEN + 300, v.HOUR + 5)
    _live(s, OPEN + 900)
    assert (s.prices.closes(OPEN + 300, v.HOUR + 5)[0] == before).all()


def test_the_shipped_forecast_starts_from_kalshis_price():
    m = json.loads(Path("config/strategy_two_forecast.json").read_text())
    s = _strategy()
    _live(s, OPEN + 300)
    closes, _ = s.prices.closes(OPEN + 300, v.HOUR + 5)
    for mark in ("10", "7"):
        got = [
            v.chance_of_yes(m["minutes_left"][mark], v.inputs(
                OPEN + 300, OPEN, closes, [(OPEN + 299.0, p - 0.01, p + 0.01)], {}))
            for p in (0.1, 0.3, 0.5, 0.7, 0.9)
        ]  # fmt: skip
        assert got == sorted(got) and got[0] < 0.35 and got[-1] > 0.65


# ---- one window, step by step ----


def test_offer_first_then_the_sellers_price():
    s = _strategy()
    assert not _at(s, 640).signals
    first = _at(s, 598)
    assert [(x.side, x.suggested_price_dollars, x.post_only) for x in first.signals] == [("yes", "0.40", True)]
    assert not _at(s, 595).signals
    second = _at(s, 592)
    assert second.cancel
    assert [(x.side, x.suggested_price_dollars, x.post_only) for x in second.signals] == [("yes", "0.42", False)]
    assert not _at(s, 588).signals  # one try a look


def test_the_rest_is_bought_when_too_few_were_on_sale():
    s = _strategy()
    _at(s, 598)
    assert not _at(s, 596, held=1).signals  # one was sold to us: the offer still has time
    for held in (1, 30):
        assert [x.side for x in _at(s, 592 if held == 1 else 589, held=held).signals] == ["yes"]
    assert not _at(s, 586, held=40).signals
    t = _strategy()
    _at(t, 598)
    assert not _at(t, 592, held=1, book=_book("0.57", "0.41")).signals  # not at any price
    assert not _at(t, 418, held=1).signals  # and never in the second look


def test_a_crossed_book_is_no_quote():
    s = _strategy()
    _at(s, 598)
    step = _at(s, 592, book=_book("0.40", "0.90"))
    assert step.cancel and not step.signals


def test_no_chase_when_the_price_ran_away():
    s = _strategy()
    assert _at(s, 598).signals
    step = _at(s, 592, book=_book("0.57", "0.41"))
    assert step.cancel and not step.signals


def test_a_late_step_does_not_pay_up():
    s = _strategy()
    assert _at(s, 598).signals
    step = _at(s, 560)
    assert step.cancel and not step.signals


def test_second_look_only_without_a_buy():
    s = _strategy()
    _at(s, 598)
    assert not _at(s, 594, held=40).signals
    assert not _at(s, 418, held=40).signals
    t = _strategy()
    assert not _at(t, 598, book=_book("0.58", "0.40")).signals  # nothing cheap on either side
    assert _at(t, 418).signals


@pytest.mark.parametrize("left", [620, 575, 500, 421, 395, 200, 70])
def test_no_buy_away_from_the_two_moments(left):
    assert not _at(_strategy(), left).signals


def test_no_forecast_without_an_hour_of_prices_or_on_the_backup_feed():
    assert not _at(_strategy(hours=False), 598).signals
    assert not _at(_strategy(), 598, source="secondary").signals


def _seen(s: v.ValueHold, monkeypatch) -> list[dict]:
    """The inputs of every forecast it makes from here on."""
    got, real = [], v.inputs
    monkeypatch.setattr(v, "inputs", lambda *a: got.append(real(*a)) or got[-1])
    return got


def test_the_running_second_counts(monkeypatch):
    """A jump in the second of the look must not leave an old price beside a new quote."""
    s = _strategy()
    got = _seen(s, monkeypatch)
    _live(s, OPEN + 300.6)
    s.prices.add(_tick(OPEN + 300.7, 1.0))
    s.evaluate(_snapshot(599.2), 0, now=OPEN + 300.8)
    assert got[0]["dist_bp"] < -1000


@pytest.mark.parametrize("clock", [-20, -5, 0])
def test_a_slow_clock_changes_nothing(monkeypatch, clock):
    s = _strategy()
    got = _seen(s, monkeypatch)
    assert _at(s, 598.4, clock=clock).signals
    t = _strategy()
    _at(t, 598.4)
    assert got[0] == pytest.approx(got[1], abs=0.02)


def test_no_forecast_without_the_last_result_until_it_is_there():
    s = _strategy()
    s._settled = list
    step = _at(s, 598)
    assert step.ask_result and not step.signals
    s._settled = lambda: LAST
    assert _at(s, 595).signals  # the look is not used up


def test_no_forecast_on_missing_quotes_or_a_hole_before_the_open():
    s = _strategy()
    _live(s, OPEN + 302)
    s._quotes[TICKER].clear()  # it was switched off until now
    assert not s.evaluate(_snapshot(598), 0, now=OPEN + 302).signals
    for hole, signals in (((OPEN - 40, OPEN - 10), 0), ((OPEN - 200, OPEN - 180), 1)):
        t = _strategy()
        _live(t, OPEN + 302, hole)
        assert len(t.evaluate(_snapshot(598), 0, now=OPEN + 302).signals) == signals


# ---- its place in the bot ----


def test_same_number_every_time():
    config = StrategyConfig(stop_loss_max_dollar_loss=20)
    sizer = PositionSizer(RiskConfig(max_position_per_market=2000, max_total_exposure_dollars=500), config)
    s = _strategy()
    signal = _at(s, 598).signals[0]
    for price, count in (("0.50", 40), ("0.25", 40), ("0.03", 40)):
        x = signal.model_copy(update={"suggested_price_dollars": price, "net_edge": 0.3})
        assert sizer.size(x, Decimal("1000"), Decimal("0")) == count


def test_a_few_lost_buys_do_not_end_the_day():
    risk = RiskManager(load_settings(FILE).risk)
    signal = _at(_strategy(), 598).signals[0]
    for _ in range(4):
        assert risk.check(signal, 25, Decimal(1000), [], 598).approved
        risk.record_trade(Decimal("-17"))


def test_its_buys_are_held():
    assert v.TAG in HELD_TO_THE_END


def test_settings_file():
    s = load_settings(FILE)
    assert (s.mode, s.strategy.profile, s.risk.max_entry_price) == ("paper", "value_hold", 0.80)
    assert s.strategy.value_hold_favorite_only  # 80 cents only with the market, only on paper
    assert 0.80 * s.strategy.value_hold_contracts <= 20
    assert s.strategy.value_hold_wait_seconds == 0
    assert [a.symbol for a in s.kalshi.assets] == ["BTC"]
    assert s.database.path != load_settings("config/settings.yaml").database.path
    for other in ("config/settings.yaml", "config/settings.live.yaml"):
        assert load_settings(other).strategy.profile == "classic"
        assert load_settings(other).risk.max_entry_price == 0.50  # the owner's rule


def test_prices_from_before_the_start_do_not_replace_live_ones():
    p = v.SecondPrices()
    p.add(_tick(OPEN + 5, "101"))
    p.fill([_tick(OPEN + 5.5, "99"), _tick(OPEN + 4.9, "98"), _tick(OPEN + 4.1, "97")])
    assert p.closes(OPEN + 6, 2)[0].tolist() == [98, 101]  # the last trade of each second


def _bot(tmp_path, monkeypatch, mode: str = "paper"):
    from src import bot as bot_module

    settings = load_settings(FILE)
    settings.mode = mode
    settings.database.path = str(tmp_path / "bot.db")
    settings.dashboard.enabled = False
    return bot_module.TradingBot(settings)


def test_live_mode_is_refused(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="needs a Kalshi key"):
        _bot(tmp_path, monkeypatch, "live")
    monkeypatch.setattr("src.bot.KalshiAuth", MagicMock())
    settings = load_settings(FILE)
    settings.mode, settings.kalshi.public_data_only = "live", False
    from src.bot import TradingBot

    with pytest.raises(ValueError, match="paper mode only"):
        TradingBot(settings)


async def test_it_holds_no_key(tmp_path, monkeypatch):
    monkeypatch.setenv("KALSHI_API_KEY_ID", "someone's key")
    b = _bot(tmp_path, monkeypatch)
    assert b._auth.get_headers("POST", "/trade-api/v2/portfolio/orders") == {}
    await b._kalshi_ws.connect()  # the socket needs a key, so it stays off
    assert b._kalshi_ws._task is None


async def test_no_switch_to_live(tmp_path, monkeypatch):
    b = _bot(tmp_path, monkeypatch)
    assert "error" in await b.switch_mode("live")
    assert b._settings.mode == "paper"


@pytest.mark.parametrize(
    "waits, seller_comes, paid", [(True, True, "0.50"), (True, False, "0.52"), (False, False, "0.52")]
)
async def test_one_window_through_the_bot(tmp_path, monkeypatch, waits, seller_comes, paid):
    """Offer, fill or pay up (or pay at once), no second buy, no sale before the end."""
    b = _bot(tmp_path, monkeypatch)
    b._settings.strategy.value_hold_wait_seconds = 4.5 if waits else 0
    await b._db.connect()
    clock = SimpleNamespace(left=598.0)
    dear = lambda: _book("0.50", "0.48")  # noqa: E731  YES is the favorite, the forecast says 60
    book = {"now": dear()}
    b._value_hold._forecast = _strategy(hours=False)._forecast
    b._value_hold.tape = TAPE
    b._dashboard_state.settlement_history["BTC"] = LAST
    monkeypatch.setattr(v, "time", SimpleNamespace(time=lambda: OPEN + 900 - clock.left))

    async def snapshot(_ticker):
        _live(b._value_hold, OPEN + 900 - clock.left)
        return _snapshot(clock.left, book["now"])

    b._data_hub.get_snapshot = snapshot
    b._kalshi_rest.get_market_result = AsyncMock(return_value=None)
    market = SimpleNamespace(
        ticker=TICKER, event_ticker="E", title="t", yes_sub_title="", volume=1000,
        close_time=datetime.now(timezone.utc) + timedelta(minutes=10),
        expiration_time=None, expected_expiration_time=None,
    )  # fmt: skip
    try:
        await b._process_market(market)
        assert (b._position_tracker.get_position(TICKER) is None) == waits
        assert b._order_manager.has_resting_entry(TICKER, "yes", v.TAG) == waits
        if seller_comes:
            book["now"] = _book("0.49", "0.50")
        for left in (594, 590, 586, 582, 420, 416, 412, 300, 120):
            clock.left = left
            await b._process_market(market)
            if left == 582:
                book["now"] = dear()
        pos = b._position_tracker.get_position(TICKER)
        assert (pos.side, pos.avg_entry_price, pos.strategy_tag) == ("yes", Decimal(paid), v.TAG)
        assert pos.count == 25
        assert not b._order_manager.get_active_orders()

        config = b._settings.strategy
        for bid, left in (("0.90", 300), ("0.02", 300), ("0.45", 80)):
            shots = {TICKER: _snapshot(left, _book(bid, "0.05"))}
            pos.entry_time = pos.last_fill_time = datetime.now(timezone.utc) - timedelta(minutes=8)
            assert not b._position_tracker.check_take_profit(shots, config)
            assert not b._position_tracker.check_stop_loss(shots)
            assert not b._position_tracker.check_pre_expiry_exits(shots)
    finally:
        await b._db.close()


async def test_a_buy_is_still_there_after_a_restart(tmp_path, monkeypatch):
    from src.data.models import CompletedTrade

    b = _bot(tmp_path, monkeypatch)
    await b._db.connect()
    row = dict(
        order_id="1", market_ticker=TICKER, side="yes", action="buy", count=10,
        price_dollars=Decimal("0.40"), fees_dollars=Decimal("0.05"), pnl_dollars=None,
        model_probability=0.5, implied_probability=0.4, entry_time=datetime.now(timezone.utc),
        strategy_tag=v.TAG, mode="paper",
    )  # fmt: skip
    try:
        await b._db.insert_trade(CompletedTrade(**row))
        await b._db.insert_trade(CompletedTrade(**row | {"count": 30, "price_dollars": Decimal("0.44")}))
        (buy,) = await b._db.get_open_buys("paper", v.TAG)
        b._position_tracker.restore({**buy, "strategy_tag": v.TAG})
        pos = b._position_tracker.get_position(TICKER)
        assert (pos.side, pos.count, pos.avg_entry_price) == ("yes", 40, Decimal("0.4300"))
        assert (pos.fees_paid, pos.strategy_tag) == (Decimal("0.1"), v.TAG)
        assert await b._db.get_open_buys("paper", "directional") == []
        done = row | {"action": "settle", "pnl_dollars": Decimal("9"), "exit_time": datetime.now(timezone.utc)}
        await b._db.insert_trade(CompletedTrade(**done))
        assert await b._db.get_open_buys("paper", v.TAG) == []
    finally:
        await b._db.close()


def test_its_own_switch_on_the_dashboard(tmp_path, monkeypatch):
    b = _bot(tmp_path, monkeypatch)
    assert b._dashboard_state.strategy_toggles == {v.TAG: True}
    assert b._entries_off("BTC") is None
    b._dashboard_state.strategy_toggles[v.TAG] = False
    assert b._entries_off("BTC")
