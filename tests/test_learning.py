"""Tests for outcome recording and learning from recorded settlements."""

from __future__ import annotations

import json
import math
import random
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import numpy as np
import pytest

from src.data.database import Database
from src.data.models import PredictionResult
from src.data.outcomes import parse_market_outcome
from src.model.learning import (
    CalibrationMap,
    LabeledPrediction,
    fit_signal_weights,
    learn,
    load_calibration_map,
    load_labeled_predictions,
    load_learned_weights,
    replay_probability,
    save_calibration_map,
    save_learned_weights,
    split_by_market,
)
from src.model.predict import HeuristicModel

# ---------------------------------------------------------------------------
# parse_market_outcome
# ---------------------------------------------------------------------------


def test_parse_settled_market():
    parsed = parse_market_outcome({
        "ticker": "KXBTC15M-26DEC171830-30",
        "status": "finalized",
        "result": "yes",
        "floor_strike": 101234.5,
        "expiration_value": "101300.12",
        "close_time": "2026-12-17T18:30:00Z",
    })
    assert parsed is not None
    assert parsed["result"] == "yes"
    assert parsed["btc_open"] == pytest.approx(101234.5)
    assert parsed["btc_close"] == pytest.approx(101300.12)
    assert parsed["settlement_time"] == datetime(2026, 12, 17, 18, 30, tzinfo=UTC)


def test_parse_unsettled_market_returns_none():
    assert parse_market_outcome({"ticker": "X", "status": "active", "result": ""}) is None
    assert parse_market_outcome({"ticker": "X", "status": "closed"}) is None
    assert parse_market_outcome({}) is None


def test_parse_voided_market_recorded_once():
    parsed = parse_market_outcome({"ticker": "X", "status": "settled", "result": "void"})
    assert parsed is not None and parsed["result"] == "void"


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------


def _prediction(prob: float, signals: dict) -> PredictionResult:
    return PredictionResult(
        probability_yes=prob, confidence=0.6, model_name="heuristic_v2", features_used=signals
    )


async def test_outcome_upsert_and_missing_query(tmp_path):
    db = Database(str(tmp_path / "bot.db"))
    await db.connect()
    try:
        await db.insert_prediction("OLD-1", _prediction(0.6, {}), 0.55, 0.05)
        await db.insert_prediction("OLD-2", _prediction(0.4, {}), 0.45, 0.05)
        # Backdate both so they count as finished markets
        old = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
        await db._db.execute("UPDATE predictions SET timestamp = ?", (old,))
        await db.insert_prediction("LIVE-1", _prediction(0.5, {}), 0.5, 0.0)
        await db.flush()

        missing = await db.get_predicted_tickers_missing_outcome()
        assert set(missing) == {"OLD-1", "OLD-2"}

        await db.insert_outcome("OLD-1", 100.0, 101.0, "yes", None)
        # A second write without prices keeps the earlier prices
        await db.insert_outcome("OLD-1", None, None, "yes", None)
        await db.flush()
        cur = await db._db.execute(
            "SELECT btc_price_at_open, result, COUNT(*) FROM outcomes WHERE market_ticker='OLD-1'"
        )
        open_px, result, count = await cur.fetchone()
        assert (open_px, result, count) == (100.0, "yes", 1)

        assert await db.get_predicted_tickers_missing_outcome() == ["OLD-2"]
        assert await db.get_recorded_outcome_tickers(["OLD-1", "OLD-2"]) == {"OLD-1"}
    finally:
        await db.close()


# ---------------------------------------------------------------------------
# Bot wiring: recording outcomes and applying the calibrator
# ---------------------------------------------------------------------------


async def test_bot_records_outcomes_and_backfills(tmp_path):
    from src.bot import TradingBot

    db = Database(str(tmp_path / "bot.db"))
    await db.connect()
    old = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    await db.insert_prediction("BACKFILL-1", _prediction(0.6, {}), 0.5, 0.1)
    await db.insert_prediction("GONE-1", _prediction(0.6, {}), 0.5, 0.1)
    await db._db.execute("UPDATE predictions SET timestamp = ?", (old,))
    await db.flush()

    rest = SimpleNamespace(get_market_raw=AsyncMock(side_effect=lambda t: {
        "BACKFILL-1": {"ticker": "BACKFILL-1", "status": "finalized", "result": "no"},
        "GONE-1": {"ticker": "GONE-1", "status": "active", "result": ""},
    }[t]))
    bot = TradingBot.__new__(TradingBot)
    bot._db = db
    bot._kalshi_rest = rest
    bot._outcome_skip = set()

    settled = {"BTC": [
        {"ticker": "NEW-1", "status": "finalized", "result": "yes", "floor_strike": 1.0},
        {"ticker": "NEW-2", "status": "finalized", "result": ""},
    ]}
    try:
        recorded = await TradingBot._record_outcomes(bot, settled)
        assert recorded == 2  # NEW-1 and BACKFILL-1
        assert bot._outcome_skip == {"GONE-1"}
        # Second pass: nothing new, already-recorded rows are not rewritten
        assert await TradingBot._record_outcomes(bot, settled) == 0
        cur = await db._db.execute("SELECT market_ticker, result FROM outcomes ORDER BY 1")
        assert await cur.fetchall() == [("BACKFILL-1", "no"), ("NEW-1", "yes")]
    finally:
        await db.close()


def test_apply_calibration_keeps_raw_probability():
    from src.bot import TradingBot

    bot = TradingBot.__new__(TradingBot)
    bot._calibration_map = CalibrationMap(x=[0.0, 1.0], y=[0.2, 0.6])
    out = TradingBot._apply_calibration(bot, _prediction(0.5, {"mom_signal": 0.1}))
    assert out.probability_yes == pytest.approx(0.4)
    assert out.features_used["uncalibrated_probability"] == 0.5
    assert out.features_used["mom_signal"] == 0.1

    bot._calibration_map = None
    same = _prediction(0.5, {})
    assert TradingBot._apply_calibration(bot, same) is same


# ---------------------------------------------------------------------------
# HeuristicModel base weights
# ---------------------------------------------------------------------------


def test_set_base_weights_only_affects_instance():
    model = HeuristicModel()
    model.set_base_weights({"momentum": 0.1, "technical": 0.5, "bogus": 9.0, "orderflow": -1})
    assert model.get_base_weights()["momentum"] == 0.1
    assert model.get_base_weights()["technical"] == 0.5
    assert model.get_base_weights()["orderflow"] == HeuristicModel.ORDERFLOW_WEIGHT
    assert HeuristicModel().get_base_weights() == HeuristicModel.default_weights()


def test_replay_matches_model_without_ema(sample_feature_vector):
    model = HeuristicModel()
    pred = model.predict(sample_feature_vector, market_ticker="T")  # first call: no EMA
    replayed = replay_probability(
        pred.features_used, sample_feature_vector.implied_probability, model.get_base_weights()
    )
    assert replayed == pytest.approx(pred.probability_yes, abs=2e-3)


# ---------------------------------------------------------------------------
# Learning on synthetic data
# ---------------------------------------------------------------------------


def _synthetic_rows(n_markets: int, rows_per_market: int = 5, seed: int = 7):
    """Momentum predicts settlement, flow points the wrong way, tech is noise."""
    rng = random.Random(seed)
    start = datetime(2026, 11, 1, tzinfo=UTC)
    rows = []
    for i in range(n_markets):
        mom = rng.uniform(-1, 1)
        flow = rng.uniform(-1, 1)
        p_true = 1 / (1 + math.exp(-(3.0 * mom - 1.5 * flow)))
        y = 1 if rng.random() < p_true else 0
        settle = (start + timedelta(minutes=15 * i)).isoformat()
        for j in range(rows_per_market):
            fu = {
                "mom_signal": mom + rng.gauss(0, 0.05),
                "tech_signal": rng.uniform(-1, 1),
                "flow_signal": flow,
                "consistency": 0.5,
                "consensus_active_signals": 5,
                "consensus_bullish": 4,
                "consensus_bearish": 1,
            }
            # A deliberately overconfident logged model
            logged = min(0.95, max(0.05, 0.5 + 0.45 * math.tanh(4 * mom)))
            rows.append(LabeledPrediction(
                ticker=f"M{i}", timestamp=settle, settlement_time=settle,
                model_probability=logged, implied_probability=0.5,
                features_used=fu, y=y,
            ))
    return rows


def test_split_by_market_holds_out_latest_markets():
    rows = _synthetic_rows(40)
    train, holdout = split_by_market(rows, 0.25)
    assert {r.ticker for r in holdout} == {f"M{i}" for i in range(30, 40)}
    assert not {r.ticker for r in train} & {r.ticker for r in holdout}


def test_fit_signal_weights_finds_signal_and_wrong_way_signal():
    fit = fit_signal_weights(_synthetic_rows(1500), prior_markets=0)
    w = fit["weights"]
    assert w["momentum"] > w["technical"]
    assert w["orderflow"] == 0.0
    assert "orderflow" in fit["wrong_way_signals"]
    # Signals with no variation keep their built-in weight
    assert w["chainlink"] == HeuristicModel.CHAINLINK_ORACLE_WEIGHT
    assert "chainlink" in fit["unchanged_signals"]
    default_total = sum(HeuristicModel.default_weights().values())
    assert sum(w.values()) == pytest.approx(default_total, abs=1e-3)


def test_shrinkage_pulls_small_samples_toward_defaults():
    fit = fit_signal_weights(_synthetic_rows(50), prior_markets=200)
    assert fit["shrinkage"] == pytest.approx(50 / 250, abs=1e-3)
    assert fit["weights"]["orderflow"] > 0  # not fully cut on thin data


def test_learn_requires_min_markets():
    result = learn(_synthetic_rows(30), min_markets=100)
    assert result.weights is None and result.calibrator is None
    assert "need 100" in result.notes[0]


def test_learn_accepts_improvements_and_round_trips(tmp_path):
    result = learn(_synthetic_rows(1200), min_markets=100, prior_markets=0)
    assert result.weights_accepted
    assert (result.weights_metrics["holdout_brier_learned_weights"]
            < result.weights_metrics["holdout_brier_default_weights"])
    assert result.calibrator is not None
    assert result.calibrator.fitted_on == "learned_weights"
    assert result.reliability

    wpath, cpath = tmp_path / "w.json", tmp_path / "c.json"
    save_learned_weights(str(wpath), result)
    save_calibration_map(str(cpath), result)
    assert load_learned_weights(str(wpath)) == result.weights["weights"]
    cal = load_calibration_map(str(cpath), require_accepted=False)
    assert cal is not None and cal.fitted_on == "learned_weights"
    probs = np.array([0.1, 0.5, 0.9])
    assert np.all(np.diff(cal.apply_many(probs)) >= 0)  # isotonic stays monotone


def test_unaccepted_files_are_not_loaded(tmp_path):
    path = tmp_path / "w.json"
    path.write_text(json.dumps({"accepted": False, "weights": {"momentum": 0.5}}))
    assert load_learned_weights(str(path)) is None
    assert load_learned_weights(str(path), require_accepted=False) == {"momentum": 0.5}
    assert load_learned_weights(str(tmp_path / "missing.json")) is None


async def test_load_labeled_predictions_prefers_uncalibrated(tmp_path):
    db_path = str(tmp_path / "bot.db")
    db = Database(db_path)
    await db.connect()
    await db.insert_prediction(
        "A", _prediction(0.7, {"uncalibrated_probability": 0.8, "mom_signal": 0.3}), 0.6, 0.1
    )
    await db.insert_prediction("B", _prediction(0.3, {}), 0.4, 0.1)
    await db.insert_prediction("C", _prediction(0.5, {}), 0.5, 0.0)
    await db.insert_outcome("A", None, None, "yes", None)
    await db.insert_outcome("B", None, None, "no", None)
    await db.insert_outcome("C", None, None, "void", None)
    await db.flush()
    await db.close()

    rows = load_labeled_predictions(db_path)
    by_ticker = {r.ticker: r for r in rows}
    assert set(by_ticker) == {"A", "B"}
    assert by_ticker["A"].model_probability == 0.8 and by_ticker["A"].y == 1
    assert by_ticker["B"].model_probability == 0.3 and by_ticker["B"].y == 0


def test_bot_loads_accepted_fits_only_when_enabled(tmp_path):
    from src.bot import TradingBot
    from src.config import LearningConfig

    wpath, cpath = tmp_path / "w.json", tmp_path / "c.json"
    wpath.write_text(json.dumps({"accepted": True, "weights": {"momentum": 0.6}}))
    cpath.write_text(json.dumps({
        "accepted": True, "method": "isotonic", "fitted_on": "learned_weights",
        "x": [0.0, 1.0], "y": [0.1, 0.9],
    }))

    def make(**flags):
        bot = TradingBot.__new__(TradingBot)
        bot._settings = SimpleNamespace(learning=LearningConfig(
            weights_path=str(wpath), calibrator_path=str(cpath), **flags
        ))
        bot._model = HeuristicModel()
        bot._calibration_map = None
        TradingBot._load_learned_model_state(bot)
        return bot

    off = make()
    assert off._model.get_base_weights() == HeuristicModel.default_weights()
    assert off._calibration_map is None

    both = make(use_learned_weights=True, use_calibrator=True)
    assert both._model.get_base_weights()["momentum"] == 0.6
    assert both._calibration_map is not None

    # A calibrator fitted on learned weights is not applied to the built-in weights
    cal_only = make(use_calibrator=True)
    assert cal_only._calibration_map is None


def test_fits_that_lose_to_the_market_price_are_not_accepted():
    rows = _synthetic_rows(1200)
    for r in rows:  # a market price that already knows the answer
        r.implied_probability = 0.97 if r.y else 0.03
    result = learn(rows, min_markets=100, prior_markets=0)
    assert not result.weights_accepted
    assert not result.calibrator_accepted
    assert result.weights_metrics["beats_market_price"] is False
