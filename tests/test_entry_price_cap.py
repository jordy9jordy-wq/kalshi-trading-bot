"""The entry price cap: no automatic buy above risk.max_entry_price (50 cents)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from src.config import RiskConfig, load_settings
from src.data.models import TradeSignal
from src.risk.risk_manager import RiskManager


def _signal(price: str, side: str = "yes", action: str = "buy") -> TradeSignal:
    return TradeSignal(
        market_ticker="KXBTC15M-TEST",
        side=side,
        action=action,
        raw_edge=0.08,
        net_edge=0.05,
        model_probability=0.7,
        implied_probability=0.6,
        confidence=0.9,
        suggested_price_dollars=price,
        timestamp=datetime.now(timezone.utc),
    )


def _check(config: RiskConfig, signal: TradeSignal):
    return RiskManager(config).check(signal, 5, Decimal("1000"), [], 600.0)


@pytest.mark.parametrize("side", ["yes", "no"])
@pytest.mark.parametrize(
    ("price", "allowed"),
    [("0.20", True), ("0.49", True), ("0.50", True), ("0.51", False), ("0.85", False)],
)
def test_buys_above_half_are_refused_on_both_sides(side, price, allowed):
    decision = _check(RiskConfig(), _signal(price, side))
    assert decision.approved is allowed
    if not allowed:
        assert "entry" in decision.reason.lower()


def test_sells_are_never_capped():
    """Taking profit at 75 cents must stay possible."""
    assert RiskManager(RiskConfig()).entry_price_allowed(_signal("0.75", action="sell"))


def test_zero_turns_the_cap_off():
    assert _check(RiskConfig(max_entry_price=0), _signal("0.65")).approved


@pytest.mark.parametrize("path", ["config/settings.yaml", "config/settings.live.yaml"])
def test_shipped_configs_use_the_50_cent_cap(path):
    assert load_settings(path).risk.max_entry_price == 0.50
