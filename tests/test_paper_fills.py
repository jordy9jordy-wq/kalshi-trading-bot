"""Paper mode fill simulation: resting orders wait for a real seller in the book."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from src.config import BotSettings, PaperConfig
from src.data.models import Orderbook, OrderbookLevel, TradeSignal
from src.execution.order_manager import OrderManager

TICKER = "KXBTC15M-TEST"


def _book(yes_bids: list[tuple[str, float]], no_bids: list[tuple[str, float]]) -> Orderbook:
    """Book with bids best-first. A NO bid at q is an offer to sell YES at 1-q."""
    return Orderbook(
        ticker=TICKER,
        yes_levels=[OrderbookLevel(price_dollars=Decimal(p), quantity=q) for p, q in yes_bids],
        no_levels=[OrderbookLevel(price_dollars=Decimal(p), quantity=q) for p, q in no_bids],
        timestamp=datetime.now(UTC),
    )


def _signal(side: str = "yes", price: str = "0.45", post_only: bool | None = None,
            action: str = "buy") -> TradeSignal:
    return TradeSignal(
        market_ticker=TICKER,
        side=side,
        action=action,
        raw_edge=0.08,
        net_edge=0.06,
        model_probability=0.60,
        implied_probability=0.50,
        confidence=0.7,
        suggested_price_dollars=price,
        suggested_count=10,
        timestamp=datetime.now(UTC),
        post_only=post_only,
    )


# YES bid 0.44, YES ask 0.48 (best NO bid 0.52 for 30 contracts)
QUIET_BOOK = _book([("0.44", 50)], [("0.52", 30), ("0.50", 40)])


@pytest.fixture
def manager(bot_settings: BotSettings) -> OrderManager:
    assert bot_settings.mode == "paper"
    assert bot_settings.paper.realistic_fills is True
    return OrderManager(None, bot_settings)  # type: ignore[arg-type]


async def test_resting_buy_does_not_fill_on_submit(manager):
    order_id = await manager.submit(_signal(price="0.45"), 10, orderbook=QUIET_BOOK)
    state = manager.get_order(order_id)
    assert state.status == "active"
    assert state.filled_count == 0
    assert manager.get_resting_order_count(TICKER, "yes") == 10


async def test_resting_buy_stays_unfilled_while_ask_is_above(manager):
    await manager.submit(_signal(price="0.45"), 10, orderbook=QUIET_BOOK)
    assert await manager.check_resting_fills({TICKER: QUIET_BOOK}) == []


async def test_resting_buy_fills_when_a_seller_reaches_its_price(manager):
    order_id = await manager.submit(_signal(price="0.45"), 10, orderbook=QUIET_BOOK)
    # NO bid rises to 0.55, i.e. someone now sells YES at 0.45
    moved = _book([("0.44", 50)], [("0.55", 25), ("0.52", 30)])
    filled = await manager.check_resting_fills({TICKER: moved})
    assert [s.order_id for s in filled] == [order_id]
    assert filled[0].filled_count == 10
    assert filled[0].status == "filled"
    # A second check must not fill it again
    assert await manager.check_resting_fills({TICKER: moved}) == []


async def test_fill_is_capped_by_size_on_offer_and_remainder_dropped(manager):
    order_id = await manager.submit(_signal(price="0.45"), 10, orderbook=QUIET_BOOK)
    thin = _book([("0.44", 50)], [("0.55", 4), ("0.52", 30)])
    filled = await manager.check_resting_fills({TICKER: thin})
    assert filled[0].filled_count == 4
    assert manager.get_order(order_id).is_terminal
    assert manager.get_resting_order_count(TICKER, "yes") == 0  # remainder dropped


async def test_two_paper_orders_share_the_same_liquidity(manager):
    first = await manager.submit(_signal(price="0.45"), 10, orderbook=QUIET_BOOK)
    second = await manager.submit(_signal(price="0.45"), 10, orderbook=QUIET_BOOK)
    moved = _book([("0.44", 50)], [("0.55", 12)])
    filled = await manager.check_resting_fills({TICKER: moved})
    assert {s.order_id: s.filled_count for s in filled} == {first: 10, second: 2}


async def test_no_side_uses_yes_bids_as_its_sellers(manager):
    # NO ask = 1 - best YES bid = 0.56
    order_id = await manager.submit(
        _signal(side="no", price="0.50"), 10, orderbook=QUIET_BOOK
    )
    assert manager.get_order(order_id).status == "active"
    moved = _book([("0.50", 20)], [("0.40", 30)])  # NO now offered at 0.50
    filled = await manager.check_resting_fills({TICKER: moved})
    assert filled[0].filled_count == 10


async def test_post_only_buy_that_crosses_is_rejected(manager):
    """Kalshi rejects a post_only order priced at or through the ask."""
    order_id = await manager.submit(
        _signal(price="0.48", post_only=True), 10, orderbook=QUIET_BOOK
    )
    assert order_id is None
    assert manager.get_active_orders() == []


async def test_taker_buy_fills_now_for_the_size_on_offer(manager):
    order_id = await manager.submit(
        _signal(price="0.48", post_only=False), 50, orderbook=QUIET_BOOK
    )
    state = manager.get_order(order_id)
    assert state.status == "filled"
    assert state.filled_count == 30  # only 30 offered at 0.48


async def test_taker_buy_below_the_ask_rests(manager):
    order_id = await manager.submit(
        _signal(price="0.46", post_only=False), 10, orderbook=QUIET_BOOK
    )
    assert manager.get_order(order_id).status == "active"


async def test_empty_book_means_the_order_rests(manager):
    empty = _book([], [])
    order_id = await manager.submit(_signal(price="0.45"), 10, orderbook=empty)
    assert manager.get_order(order_id).filled_count == 0
    assert await manager.check_resting_fills({TICKER: empty}) == []


async def test_unfilled_resting_order_can_be_canceled(manager):
    order_id = await manager.submit(_signal(price="0.45"), 10, orderbook=QUIET_BOOK)
    assert await manager.cancel_stale_orders(max_age_seconds=0) == 1
    assert manager.get_order(order_id).status == "canceled"
    moved = _book([("0.44", 50)], [("0.55", 25)])
    assert await manager.check_resting_fills({TICKER: moved}) == []


async def test_sells_still_fill_instantly(manager):
    """Exit code books P&L on submission, so paper sells are not simulated."""
    order_id = await manager.submit(
        _signal(price="0.60", action="sell"), 10, orderbook=QUIET_BOOK
    )
    assert manager.get_order(order_id).status == "filled"


async def test_realistic_fills_can_be_turned_off(bot_settings):
    bot_settings.paper = PaperConfig(realistic_fills=False)
    manager = OrderManager(None, bot_settings)  # type: ignore[arg-type]
    order_id = await manager.submit(_signal(price="0.45"), 10, orderbook=QUIET_BOOK)
    assert manager.get_order(order_id).filled_count == 10
    assert await manager.check_resting_fills({TICKER: QUIET_BOOK}) == []
