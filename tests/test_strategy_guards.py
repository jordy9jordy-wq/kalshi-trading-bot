"""Trades that must not happen: no opinion, a broken streak, or against BTC's lead."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from src.config import StrategyConfig
from src.data.models import (
    FeatureVector,
    MarketSnapshot,
    Orderbook,
    OrderbookLevel,
    PredictionResult,
    TradeSignal,
)
from src.model.predict import HeuristicModel
from src.strategy.edge_detector import EdgeDetector
from src.strategy.market_maker import MarketMaker
from src.strategy.signal_combiner import SignalCombiner
from src.strategy.trend_continuation_detector import TrendContinuationDetector

NOW = datetime(2026, 12, 22, 17, 3, 0, tzinfo=timezone.utc)  # 3 minutes into a window


def _snapshot(yes: str, no: str, *, asset: str = "BTC", tte: float = 720.0) -> MarketSnapshot:
    book = Orderbook(
        ticker=f"KX{asset}15M-26DEC221215-15",
        yes_levels=[OrderbookLevel(price_dollars=Decimal(yes), quantity=500)],
        no_levels=[OrderbookLevel(price_dollars=Decimal(no), quantity=500)],
        timestamp=NOW,
    )
    return MarketSnapshot(
        timestamp=NOW,
        market_ticker=book.ticker,
        spot_price=Decimal("88000"),
        orderbook=book,
        implied_yes_prob=book.implied_yes_prob,
        spread=book.spread,
        time_to_expiry_seconds=tte,
        time_elapsed_seconds=900.0 - tte,
        volume=1000,
    )


def _prediction(p: float, **kwargs) -> PredictionResult:
    return PredictionResult(
        probability_yes=p, confidence=0.9, model_name="t", features_used={}, **kwargs
    )


def _features(asset: str = "BTC", **kwargs) -> FeatureVector:
    return FeatureVector(timestamp=NOW, market_ticker=f"KX{asset}15M-26DEC221215-15", **kwargs)


# --- no opinion ----------------------------------------------------------------------


def test_not_knowing_is_not_an_edge():
    """50% because the signals disagree looked like a 7-cent edge on a 43-cent market."""
    detector = EdgeDetector(StrategyConfig(min_edge_threshold=0.01, no_side_edge_multiplier=1.0))
    snapshot = _snapshot("0.42", "0.56")
    assert detector.detect(_prediction(0.50), snapshot) is not None
    assert detector.detect(_prediction(0.50, has_opinion=False), snapshot) is None
    assert "no opinion" in detector.last_analysis["decision"]


def test_model_says_when_it_has_no_opinion():
    result = HeuristicModel().predict(_features())
    assert result.probability_yes == 0.50
    assert result.has_opinion is False


def test_a_past_lean_is_not_an_opinion_about_now():
    """Smoothing carries the last lean forward; the signals themselves say nothing."""
    model = HeuristicModel()
    model._prev_probabilities["T"] = 0.55
    result = model.predict(_features(), market_ticker="T")
    assert result.probability_yes != 0.50
    assert result.has_opinion is False


def test_no_quotes_without_an_opinion():
    maker = MarketMaker(StrategyConfig(), None)
    snapshot = _snapshot("0.39", "0.51")
    assert maker.generate_quotes(_prediction(0.52), snapshot, 0)
    assert maker.generate_quotes(_prediction(0.50, has_opinion=False), snapshot, 0) == []


# --- streaks -------------------------------------------------------------------------


@pytest.mark.parametrize(("newest_close_minutes_ago", "trades"), [(3, True), (18, False)])
def test_streak_must_include_the_window_that_just_closed(newest_close_minutes_ago, trades):
    """Early in a window the newest result may still be missing from the list."""
    newest = NOW - timedelta(minutes=newest_close_minutes_ago)
    history = [
        {"result": "yes", "close_time": (newest - timedelta(minutes=15 * i)).isoformat()}
        for i in range(2)
    ]
    detector = TrendContinuationDetector(
        StrategyConfig(
            trend_continuation_enabled=True,
            trend_continuation_min_streak=2,
            trend_continuation_max_phase=3,
        ),
        {"BTC": history},
    )
    signal = detector.detect(_prediction(0.5), _features(), _snapshot("0.44", "0.54"))
    assert (signal is not None) is trades
    if not trades:
        assert "waiting for the last window" in detector.last_analysis["decision"]


# --- BTC lead for ETH ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("directional_on", "btc_lead", "expected"),
    [
        (True, 0.5, ["yes"]),
        (True, -0.5, []),  # BTC is falling: no ETH "up" bet on its lead
        (True, 0.05, []),  # lead too weak: ETH stays blocked
        (False, 0.5, []),  # the directional switch is off
    ],
)
def test_btc_lead_override(directional_on, btc_lead, expected):
    combiner = SignalCombiner(
        StrategyConfig(
            directional_enabled=directional_on,
            asset_directional_disabled=["ETH"],
            btc_beta_enabled=True,
            btc_beta_min_signal=0.2,
            edge_confirmation_cycles=1,
            phase_filter_enabled=False,
            quiet_hours_enabled=False,
            trend_guard_enabled=False,
            ppe_filter_enabled=False,
            use_market_maker=False,
        )
    )
    signal = TradeSignal(
        market_ticker="KXETH15M-26DEC221215-15",
        side="yes",
        action="buy",
        raw_edge=0.1,
        net_edge=0.08,
        model_probability=0.6,
        implied_probability=0.45,
        confidence=0.9,
        suggested_price_dollars="0.45",
        timestamp=NOW,
        signal_type="directional",
    )
    combiner._edge_detector.detect = MagicMock(return_value=signal)
    signals = combiner.evaluate(
        _prediction(0.6),
        _snapshot("0.44", "0.54", asset="ETH"),
        0,
        features=_features("ETH", btc_beta_signal=btc_lead),
    )
    assert [s.side for s in signals if s.signal_type == "directional"] == expected


# --- one meaning for model_probability -----------------------------------------------


def test_market_maker_quotes_report_the_chance_of_yes():
    """The sizer flips the number for NO; a NO quote that flips it first is flipped twice."""
    quotes = MarketMaker(StrategyConfig(mm_min_spread=0.05)).generate_quotes(
        _prediction(0.58), _snapshot("0.44", "0.44"), 0
    )
    assert {q.side for q in quotes} == {"yes", "no"}
    assert {q.model_probability for q in quotes} == {0.58}
