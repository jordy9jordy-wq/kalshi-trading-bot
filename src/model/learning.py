"""Learn from recorded settlements: signal weights and a probability calibrator.

The bot logs a prediction for every market it watches (``predictions``) and,
since outcomes are recorded, how that market settled (``outcomes``). This
module joins the two and fits:

1. **Signal weights** for ``HeuristicModel``: a logistic regression of the
   settlement on the logged signal values, with the market's implied
   probability as a control so each coefficient measures information the
   market price does not already carry. Positive coefficients become the new
   relative weights (rescaled to the model's existing total, then shrunk
   toward the built-in weights while data is thin).
2. **An isotonic calibrator** that maps the model's output probability to the
   observed settlement rate.

Both are checked on a time-ordered holdout of later markets and only marked
``accepted`` when they beat what the bot does today *and* the market price
alone on those markets: a model that cannot beat the price has no edge to size. The bot
loads them only when ``learning.use_learned_weights`` /
``learning.use_calibrator`` are turned on in settings.

Rows are heavily correlated (one prediction every few seconds per market), so
every market gets equal total weight in fitting and scoring.
"""

from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from src.model.predict import HeuristicModel

# features_used key -> HeuristicModel signal name
SIGNAL_KEYS: dict[str, str] = {
    "mom_signal": "momentum",
    "tech_signal": "technical",
    "flow_signal": "orderflow",
    "mr_signal": "mean_reversion",
    "time_decay_signal": "time_decay",
    "cross_exchange_signal": "cross_exchange",
    "taker_signal": "taker_flow",
    "settlement_signal": "settlement_bias",
    "cross_asset_signal": "cross_asset",
    "chainlink_signal": "chainlink",
    "btc_beta_signal": "btc_beta",
    "hour_signal": "hour_signal",
    "funding_signal": "funding_rate",
    "predicted_funding_signal": "predicted_funding",
    "liquidation_signal": "liquidation",
    "funding_divergence_signal": "funding_divergence",
    "liquidation_ratio_signal": "liquidation_ratio",
    "ppe_signal": "path_efficiency",
}

WEIGHTS_FORMAT_VERSION = 1


@dataclass
class LabeledPrediction:
    ticker: str
    timestamp: str
    settlement_time: str | None
    model_probability: float  # what the model said before any calibration
    implied_probability: float
    features_used: dict
    y: int  # 1 if the market settled YES


@dataclass
class CalibrationMap:
    """Piecewise-linear isotonic map, stored as plain numbers (no pickle)."""

    x: list[float]
    y: list[float]
    fitted_on: str = "logged_model"
    metrics: dict = field(default_factory=dict)

    def apply(self, probability: float) -> float:
        if not self.x:
            return probability
        value = float(np.interp(probability, self.x, self.y))
        return float(min(0.99, max(0.01, value)))

    def apply_many(self, probabilities: np.ndarray) -> np.ndarray:
        return np.clip(np.interp(probabilities, self.x, self.y), 0.01, 0.99)


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------


def load_labeled_predictions(db_path: str) -> list[LabeledPrediction]:
    """Join logged predictions with recorded yes/no settlements, oldest first."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        cursor = conn.execute(
            """SELECT p.market_ticker, p.timestamp, o.settlement_time,
                      p.model_probability, p.implied_probability,
                      p.features_json, o.result
            FROM predictions p
            JOIN outcomes o ON o.market_ticker = p.market_ticker
            WHERE o.result IN ('yes', 'no')
            ORDER BY p.timestamp"""
        )
        rows = cursor.fetchall()
    finally:
        conn.close()

    out: list[LabeledPrediction] = []
    for ticker, ts, settle_ts, model_p, implied, features_json, result in rows:
        try:
            fu = json.loads(features_json) if features_json else {}
        except (json.JSONDecodeError, TypeError):
            fu = {}
        raw = fu.get("uncalibrated_probability")
        prob = float(raw) if raw is not None else float(model_p)
        out.append(
            LabeledPrediction(
                ticker=ticker,
                timestamp=ts,
                settlement_time=settle_ts,
                model_probability=prob,
                implied_probability=float(implied) if implied is not None else 0.5,
                features_used=fu,
                y=1 if result == "yes" else 0,
            )
        )
    return out


def market_weights(rows: list[LabeledPrediction]) -> np.ndarray:
    """Sample weights that give every market a total weight of 1."""
    counts: dict[str, int] = defaultdict(int)
    for r in rows:
        counts[r.ticker] += 1
    return np.array([1.0 / counts[r.ticker] for r in rows])


def split_by_market(
    rows: list[LabeledPrediction], holdout_fraction: float
) -> tuple[list[LabeledPrediction], list[LabeledPrediction]]:
    """Time-ordered split: the latest markets form the holdout."""
    last_seen: dict[str, str] = {}
    for r in rows:
        key = r.settlement_time or r.timestamp
        if key > last_seen.get(r.ticker, ""):
            last_seen[r.ticker] = key
    ordered = sorted(last_seen, key=lambda t: last_seen[t])
    n_holdout = int(round(len(ordered) * holdout_fraction))
    holdout_markets = set(ordered[len(ordered) - n_holdout:]) if n_holdout else set()
    train = [r for r in rows if r.ticker not in holdout_markets]
    holdout = [r for r in rows if r.ticker in holdout_markets]
    return train, holdout


def n_markets(rows: list[LabeledPrediction]) -> int:
    return len({r.ticker for r in rows})


# ---------------------------------------------------------------------------
# Scoring helpers
# ---------------------------------------------------------------------------


def brier(p: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    return float(np.sum(w * (p - y) ** 2) / np.sum(w))


def log_loss(p: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    p = np.clip(p, 1e-4, 1 - 1e-4)
    return float(-np.sum(w * (y * np.log(p) + (1 - y) * np.log(1 - p))) / np.sum(w))


def reliability_table(
    p: np.ndarray, y: np.ndarray, w: np.ndarray, bins: int = 10
) -> list[dict]:
    """Per probability bucket: markets' weight, mean prediction, actual YES rate."""
    table = []
    edges = np.linspace(0.0, 1.0, bins + 1)
    for lo, hi in zip(edges[:-1], edges[1:]):
        mask = (p >= lo) & (p < hi if hi < 1.0 else p <= hi)
        weight = float(np.sum(w[mask]))
        if weight <= 0:
            continue
        table.append({
            "bin": f"{lo:.1f}-{hi:.1f}",
            "markets": round(weight, 1),
            "mean_predicted": round(float(np.sum(w[mask] * p[mask]) / weight), 4),
            "actual_yes_rate": round(float(np.sum(w[mask] * y[mask]) / weight), 4),
        })
    return table


# ---------------------------------------------------------------------------
# Replaying the heuristic combiner with different weights
# ---------------------------------------------------------------------------


def replay_probability(fu: dict, implied: float, weights: dict[str, float]) -> float:
    """Recompute HeuristicModel's output from logged signals and given weights.

    Mirrors ``HeuristicModel.predict`` from the weighted sum onward (consensus
    gate, clamp with strong-momentum widening, dead zone, market anchor). It
    leaves out per-market EMA smoothing and session multipliers, and uses the
    logged time-decay signal, so it is for comparing weight sets against each
    other on the same rows, not for reproducing logged values exactly.
    """
    m = HeuristicModel
    raw = sum(weights.get(name, 0.0) * float(fu.get(key, 0.0) or 0.0)
              for key, name in SIGNAL_KEYS.items())

    n_active = int(fu.get("consensus_active_signals", 3) or 0)
    n_bull = int(fu.get("consensus_bullish", 0) or 0)
    n_bear = int(fu.get("consensus_bearish", 0) or 0)
    if n_active < 3:
        raw = 0.0
    elif max(n_bull, n_bear) / n_active < 0.60:
        raw *= 0.3

    effective_max = m.MAX_ADJUSTMENT
    mom = float(fu.get("mom_signal", 0.0) or 0.0)
    if float(fu.get("consistency", 0.5) or 0.5) == 1.0 and abs(mom) > 0.3:
        strength = (abs(mom) - 0.3) / 0.7
        effective_max = m.MAX_ADJUSTMENT + strength * (
            m.STRONG_MOMENTUM_MAX_ADJUSTMENT - m.MAX_ADJUSTMENT
        )
    probability = 0.5 + max(-effective_max, min(effective_max, raw))
    if abs(probability - 0.5) < m.DEAD_ZONE:
        probability = 0.5

    if probability != 0.5:
        same_side = (probability > 0.5) == (implied > 0.5)
        anchor_w = m.MARKET_ANCHOR_WEIGHT if same_side else m.MARKET_ANCHOR_DISAGREE_WEIGHT
        probability = (1 - anchor_w) * probability + anchor_w * implied
    return max(0.05, min(0.95, probability))


def replay_many(rows: list[LabeledPrediction], weights: dict[str, float]) -> np.ndarray:
    return np.array([
        replay_probability(r.features_used, r.implied_probability, weights) for r in rows
    ])


# ---------------------------------------------------------------------------
# Fitting
# ---------------------------------------------------------------------------


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(p, 0.01, 0.99)
    return np.log(p / (1 - p))


def fit_signal_weights(
    rows: list[LabeledPrediction],
    prior_markets: int = 200,
) -> dict:
    """Fit relative signal weights from labeled rows.

    Returns a dict with ``weights`` (ready for ``HeuristicModel.set_base_weights``),
    the raw ``coefficients``, the ``shrinkage`` toward the built-in weights, and
    the signals that pointed the wrong way (negative coefficient, weight 0).
    """
    from sklearn.linear_model import LogisticRegression

    defaults = HeuristicModel.default_weights()
    keys = list(SIGNAL_KEYS)
    signals = np.array([[float(r.features_used.get(k, 0.0) or 0.0) for k in keys] for r in rows])
    implied = np.array([r.implied_probability for r in rows])
    y = np.array([r.y for r in rows])
    w = market_weights(rows)

    if len(set(y.tolist())) < 2:
        raise ValueError("Need both YES and NO settlements to fit weights")

    # Signals that never moved carry no evidence: keep their default weight.
    mean = np.sum(w[:, None] * signals, axis=0) / np.sum(w)
    std = np.sqrt(np.sum(w[:, None] * (signals - mean) ** 2, axis=0) / np.sum(w))
    active = std > 1e-6

    design = np.column_stack([signals[:, active], _logit(implied)])
    clf = LogisticRegression(max_iter=2000)  # default L2 penalty, strength 1.0
    clf.fit(design, y, sample_weight=w * len(set(r.ticker for r in rows)) / np.sum(w))
    coefs_active = clf.coef_[0][:-1]

    coefficients: dict[str, float] = {}
    idx = 0
    for k, is_active in zip(keys, active):
        name = SIGNAL_KEYS[k]
        if is_active:
            coefficients[name] = float(coefs_active[idx])
            idx += 1

    total = sum(defaults.values())
    frozen_total = sum(defaults[SIGNAL_KEYS[k]] for k, a in zip(keys, active) if not a)
    learnable_total = total - frozen_total
    positive = {n: max(0.0, c) for n, c in coefficients.items()}
    pos_sum = sum(positive.values())
    if pos_sum <= 0:
        raise ValueError("No signal had a positive relationship with settlement")

    learned = dict(defaults)
    for name, c in positive.items():
        learned[name] = learnable_total * c / pos_sum

    markets = n_markets(rows)
    alpha = markets / (markets + prior_markets)
    blended = {
        name: alpha * learned[name] + (1 - alpha) * defaults[name] for name in defaults
    }
    return {
        "weights": {k: round(v, 5) for k, v in blended.items()},
        "unshrunk_weights": {k: round(v, 5) for k, v in learned.items()},
        "coefficients": {k: round(v, 4) for k, v in coefficients.items()},
        "market_price_coefficient": round(float(clf.coef_[0][-1]), 4),
        "wrong_way_signals": sorted(n for n, c in coefficients.items() if c < 0),
        "unchanged_signals": sorted(SIGNAL_KEYS[k] for k, a in zip(keys, active) if not a),
        "shrinkage": round(alpha, 3),
    }


def fit_calibration_map(
    probabilities: np.ndarray, y: np.ndarray, w: np.ndarray, fitted_on: str
) -> CalibrationMap:
    from sklearn.isotonic import IsotonicRegression

    iso = IsotonicRegression(y_min=0.01, y_max=0.99, out_of_bounds="clip")
    iso.fit(probabilities, y, sample_weight=w)
    return CalibrationMap(
        x=[round(float(v), 6) for v in iso.X_thresholds_],
        y=[round(float(v), 6) for v in iso.y_thresholds_],
        fitted_on=fitted_on,
    )


@dataclass
class LearningResult:
    total_markets: int
    train_markets: int
    holdout_markets: int
    yes_rate: float
    weights: dict | None
    weights_accepted: bool
    weights_metrics: dict
    calibrator: CalibrationMap | None
    calibrator_accepted: bool
    calibrator_metrics: dict
    baseline_metrics: dict
    reliability: list[dict]
    notes: list[str]


def learn(
    rows: list[LabeledPrediction],
    holdout_fraction: float = 0.25,
    min_markets: int = 100,
    prior_markets: int = 200,
) -> LearningResult:
    """Fit weights and a calibrator, score them on later markets, refit on all."""
    notes: list[str] = []
    total = n_markets(rows)
    defaults = HeuristicModel.default_weights()
    y_all = np.array([r.y for r in rows])
    yes_rate = float(np.sum(market_weights(rows) * y_all) / max(1, total)) if rows else 0.0

    empty = LearningResult(
        total, 0, 0, yes_rate, None, False, {}, None, False, {}, {}, [], notes
    )
    if total < min_markets:
        notes.append(
            f"Only {total} settled markets with predictions; need {min_markets} "
            "before fitting. Keep the bot running to record more."
        )
        return empty

    train, holdout = split_by_market(rows, holdout_fraction)
    if not holdout or not train:
        notes.append("Not enough markets to hold some out for checking.")
        return empty

    y_tr = np.array([r.y for r in train])
    w_tr = market_weights(train)
    y_ho = np.array([r.y for r in holdout])
    w_ho = market_weights(holdout)

    logged_ho = np.array([r.model_probability for r in holdout])
    implied_ho = np.array([r.implied_probability for r in holdout])
    baseline = {
        "logged_model_brier": round(brier(logged_ho, y_ho, w_ho), 5),
        "market_implied_brier": round(brier(implied_ho, y_ho, w_ho), 5),
        "logged_model_log_loss": round(log_loss(logged_ho, y_ho, w_ho), 5),
        "market_implied_log_loss": round(log_loss(implied_ho, y_ho, w_ho), 5),
    }

    # --- Signal weights ---
    weights_result: dict | None = None
    weights_accepted = False
    weights_metrics: dict = {}
    try:
        fit_tr = fit_signal_weights(train, prior_markets=prior_markets)
        default_replay = replay_many(holdout, defaults)
        learned_replay = replay_many(holdout, fit_tr["weights"])
        weights_metrics = {
            "holdout_brier_default_weights": round(brier(default_replay, y_ho, w_ho), 5),
            "holdout_brier_learned_weights": round(brier(learned_replay, y_ho, w_ho), 5),
        }
        beats_builtin = (
            weights_metrics["holdout_brier_learned_weights"]
            < weights_metrics["holdout_brier_default_weights"]
        )
        beats_market = (
            weights_metrics["holdout_brier_learned_weights"]
            < baseline["market_implied_brier"]
        )
        weights_metrics["beats_market_price"] = beats_market
        weights_accepted = beats_builtin and beats_market
        # Refit on every market for the saved weights
        weights_result = fit_signal_weights(rows, prior_markets=prior_markets)
        if not beats_builtin:
            notes.append("Learned weights did not beat the built-in weights on later markets.")
        elif not beats_market:
            notes.append(
                "Learned weights beat the built-in weights but not the market price "
                "on later markets, so they are not accepted."
            )
    except (ValueError, ImportError) as exc:
        notes.append(f"Weight fit skipped: {exc}")

    # --- Calibrator ---
    if weights_accepted and weights_result is not None:
        fitted_on = "learned_weights"
        source_tr = replay_many(train, fit_tr["weights"])
        source_ho = replay_many(holdout, fit_tr["weights"])
        source_all = replay_many(rows, weights_result["weights"])
    else:
        fitted_on = "logged_model"
        source_tr = np.array([r.model_probability for r in train])
        source_ho = logged_ho
        source_all = np.array([r.model_probability for r in rows])

    calibrator: CalibrationMap | None = None
    calibrator_accepted = False
    calibrator_metrics: dict = {}
    try:
        cal_tr = fit_calibration_map(source_tr, y_tr, w_tr, fitted_on)
        calibrated_ho = cal_tr.apply_many(source_ho)
        calibrator_metrics = {
            "fitted_on": fitted_on,
            "holdout_brier_uncalibrated": round(brier(source_ho, y_ho, w_ho), 5),
            "holdout_brier_calibrated": round(brier(calibrated_ho, y_ho, w_ho), 5),
        }
        improves = (
            calibrator_metrics["holdout_brier_calibrated"]
            < calibrator_metrics["holdout_brier_uncalibrated"]
        )
        cal_beats_market = (
            calibrator_metrics["holdout_brier_calibrated"] < baseline["market_implied_brier"]
        )
        calibrator_metrics["beats_market_price"] = cal_beats_market
        calibrator_accepted = improves and cal_beats_market
        calibrator = fit_calibration_map(source_all, y_all, market_weights(rows), fitted_on)
        calibrator.metrics = calibrator_metrics
        if not improves:
            notes.append("Calibrator did not improve later markets; leaving it off.")
        elif not cal_beats_market:
            notes.append(
                "Calibrated model still scored worse than the market price on later "
                "markets, so the calibrator is not accepted."
            )
    except ImportError as exc:
        notes.append(f"Calibrator fit skipped: {exc}")

    if baseline["logged_model_brier"] >= baseline["market_implied_brier"]:
        notes.append(
            "On later markets the market price alone scored at least as well as the "
            "model (Brier). Edge the model reports there is likely noise."
        )

    return LearningResult(
        total_markets=total,
        train_markets=n_markets(train),
        holdout_markets=n_markets(holdout),
        yes_rate=round(yes_rate, 4),
        weights=weights_result,
        weights_accepted=weights_accepted,
        weights_metrics=weights_metrics,
        calibrator=calibrator,
        calibrator_accepted=calibrator_accepted,
        calibrator_metrics=calibrator_metrics,
        baseline_metrics=baseline,
        reliability=reliability_table(logged_ho, y_ho, w_ho),
        notes=notes,
    )


# ---------------------------------------------------------------------------
# Persistence (plain JSON so the bot needs neither sklearn nor pickle at runtime)
# ---------------------------------------------------------------------------


def _now() -> str:
    return datetime.now(UTC).isoformat()


def save_learned_weights(path: str, result: LearningResult) -> None:
    if result.weights is None:
        return
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": WEIGHTS_FORMAT_VERSION,
        "fitted_at": _now(),
        "accepted": result.weights_accepted,
        "markets": result.total_markets,
        "metrics": result.weights_metrics,
        "default_weights": HeuristicModel.default_weights(),
        **result.weights,
    }
    Path(path).write_text(json.dumps(payload, indent=2))


def save_calibration_map(path: str, result: LearningResult) -> None:
    if result.calibrator is None:
        return
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": WEIGHTS_FORMAT_VERSION,
        "method": "isotonic",
        "fitted_at": _now(),
        "accepted": result.calibrator_accepted,
        "markets": result.total_markets,
        "fitted_on": result.calibrator.fitted_on,
        "metrics": result.calibrator.metrics,
        "x": result.calibrator.x,
        "y": result.calibrator.y,
    }
    Path(path).write_text(json.dumps(payload, indent=2))


def load_learned_weights(path: str, require_accepted: bool = True) -> dict[str, float] | None:
    """Weights from ``save_learned_weights``, or None if missing or not accepted."""
    p = Path(path)
    if not p.exists():
        return None
    data = json.loads(p.read_text())
    if require_accepted and not data.get("accepted"):
        return None
    weights = data.get("weights") or {}
    return {k: float(v) for k, v in weights.items() if math.isfinite(float(v))}


def load_calibration_map(path: str, require_accepted: bool = True) -> CalibrationMap | None:
    """Calibrator from ``save_calibration_map``, or None if missing or not accepted."""
    p = Path(path)
    if not p.exists():
        return None
    data = json.loads(p.read_text())
    if require_accepted and not data.get("accepted"):
        return None
    if data.get("method") != "isotonic" or not data.get("x"):
        return None
    return CalibrationMap(
        x=[float(v) for v in data["x"]],
        y=[float(v) for v in data["y"]],
        fitted_on=data.get("fitted_on", "logged_model"),
        metrics=data.get("metrics", {}),
    )
