"""Tests for statistical fair value pricing."""

import numpy as np
import pytest
from decimal import Decimal

from src.strategy.fair_value import (
    parse_strike_price,
    compute_fair_value,
    compute_fair_value_from_prices,
)


class TestParseStrikePrice:
    def test_basic_price(self):
        assert parse_strike_price("$66,357.71 or above") == Decimal("66357.71")

    def test_no_cents(self):
        assert parse_strike_price("$97,500 or above") == Decimal("97500")

    def test_large_price(self):
        assert parse_strike_price("$100,000.00 or above") == Decimal("100000.00")

    def test_no_comma(self):
        assert parse_strike_price("$500.50 or above") == Decimal("500.50")

    def test_no_match(self):
        assert parse_strike_price("some random text") is None

    def test_empty(self):
        assert parse_strike_price("") is None


class TestComputeFairValue:
    def test_at_the_money(self):
        """When BTC is exactly at strike, fair value should be ~0.50."""
        fv = compute_fair_value(
            spot_price=66000.0,
            strike_price=66000.0,
            realized_vol=0.0001,
            time_to_expiry_seconds=600,
            n_price_ticks=3000,
        )
        assert fv is not None
        assert 0.45 < fv < 0.55

    def test_deep_in_the_money(self):
        """When BTC is well above strike, fair value should be high."""
        fv = compute_fair_value(
            spot_price=67000.0,
            strike_price=66000.0,
            realized_vol=0.0001,
            time_to_expiry_seconds=300,
            n_price_ticks=3000,
        )
        assert fv is not None
        assert fv > 0.80

    def test_deep_out_of_the_money(self):
        """When BTC is well below strike, fair value should be low."""
        fv = compute_fair_value(
            spot_price=65000.0,
            strike_price=66000.0,
            realized_vol=0.0001,
            time_to_expiry_seconds=300,
            n_price_ticks=3000,
        )
        assert fv is not None
        assert fv < 0.20

    def test_more_time_increases_uncertainty(self):
        """With more time, ATM option should stay near 0.50 but OTM gets closer to 0.50."""
        fv_short = compute_fair_value(
            spot_price=65500.0,
            strike_price=66000.0,
            realized_vol=0.0001,
            time_to_expiry_seconds=60,
            n_price_ticks=600,
        )
        fv_long = compute_fair_value(
            spot_price=65500.0,
            strike_price=66000.0,
            realized_vol=0.0001,
            time_to_expiry_seconds=900,
            n_price_ticks=9000,
        )
        assert fv_short is not None and fv_long is not None
        # With more time, OTM option is closer to 0.50
        assert fv_long > fv_short

    def test_higher_vol_increases_uncertainty(self):
        """Higher vol should push OTM option closer to 0.50."""
        fv_low_vol = compute_fair_value(
            spot_price=65500.0,
            strike_price=66000.0,
            realized_vol=0.00005,
            time_to_expiry_seconds=300,
            n_price_ticks=3000,
        )
        fv_high_vol = compute_fair_value(
            spot_price=65500.0,
            strike_price=66000.0,
            realized_vol=0.0005,
            time_to_expiry_seconds=300,
            n_price_ticks=3000,
        )
        assert fv_low_vol is not None and fv_high_vol is not None
        # Higher vol gives more chance of reaching strike
        assert fv_high_vol > fv_low_vol

    def test_clamped_output(self):
        """Output should be clamped to [0.02, 0.98]."""
        # Very deep ITM
        fv = compute_fair_value(
            spot_price=70000.0,
            strike_price=60000.0,
            realized_vol=0.00001,
            time_to_expiry_seconds=60,
            n_price_ticks=600,
        )
        assert fv is not None
        assert fv <= 0.98

    def test_invalid_inputs(self):
        assert compute_fair_value(0, 66000, 0.001, 300, 3000) is None
        assert compute_fair_value(66000, 0, 0.001, 300, 3000) is None
        assert compute_fair_value(66000, 66000, 0, 300, 3000) is None
        assert compute_fair_value(66000, 66000, 0.001, 0, 3000) is None
        assert compute_fair_value(66000, 66000, 0.001, 300, 5) is None


class TestComputeFairValueFromPrices:
    def test_with_trending_prices(self):
        """Trending up above strike should give high fair value."""
        # Simulate BTC trending up from 65800 to 66200 over 300s
        prices = np.linspace(65800, 66200, 3000)
        # Add some noise
        rng = np.random.default_rng(42)
        prices = prices + rng.normal(0, 5, len(prices))

        fv = compute_fair_value_from_prices(
            spot_price=66200.0,
            strike_price=66000.0,
            price_history=prices,
            time_to_expiry_seconds=600,
        )
        assert fv is not None
        assert fv > 0.50  # Above strike, should be > 50%

    def test_insufficient_data(self):
        prices = np.array([66000.0] * 10)
        fv = compute_fair_value_from_prices(
            spot_price=66000.0,
            strike_price=66000.0,
            price_history=prices,
            time_to_expiry_seconds=300,
        )
        assert fv is None  # Not enough data points


class TestSettlementAveraging:
    """Kalshi settles on the 60-second average before the close, not the last price."""

    VOL = 0.0001  # per-tick, 10 ticks/sec over a 300s window
    TICKS = 3000

    def _fv(self, spot, strike, t, **kw):
        return compute_fair_value(spot, strike, self.VOL, t, self.TICKS, **kw)

    def test_averaging_sharpens_probability_far_from_window(self):
        """With 15 min left the effect is small but pushes away from 50%."""
        plain = self._fv(66100, 66000, 900, settlement_avg_seconds=0)
        avg = self._fv(66100, 66000, 900)
        assert avg > plain > 0.5
        assert avg - plain < 0.02

    def test_averaging_matters_most_near_expiry(self):
        """At 60s left only a third of the variance remains."""
        plain = self._fv(66050, 66000, 60, settlement_avg_seconds=0)
        avg = self._fv(66050, 66000, 60)
        assert avg - plain > 0.03

    def test_at_the_money_is_unchanged(self):
        assert self._fv(66000, 66000, 300) == pytest.approx(0.5)

    def test_inside_window_locked_average_dominates(self):
        """10s left, 50s averaged well above strike: a late dip to the strike
        cannot pull the average under it."""
        fv = self._fv(66000, 66000, 10, realized_avg_price=66100)
        assert fv == pytest.approx(0.98)
        # Same spot without the locked-in average looks like a coin flip
        assert self._fv(66000, 66000, 10) == pytest.approx(0.5)

    def test_inside_window_spot_above_but_average_below(self):
        """Spot popped above the strike late, but the average so far is below."""
        fv = self._fv(66020, 66000, 5, realized_avg_price=65950)
        assert fv < 0.05

    def test_continuous_at_window_boundary(self):
        a = self._fv(66030, 66000, 60.0)
        b = self._fv(66030, 66000, 59.9, realized_avg_price=66030)
        assert a == pytest.approx(b, abs=0.01)

    def test_from_prices_uses_observed_average(self):
        """The wrapper derives the locked-in mean from recent price history."""
        rng = np.random.default_rng(0)
        # 300s of history at 10 ticks/s; last 50s sit ~$100 above the strike,
        # final tick drops back to the strike.
        early = 66000 + rng.normal(0, 2, 2500)
        late = 66100 + rng.normal(0, 2, 500)
        prices = np.concatenate([early, late])
        prices[-1] = 66000.0
        fv = compute_fair_value_from_prices(66000.0, 66000.0, prices, 10.0)
        assert fv is not None and fv > 0.9
