"""Tests for the per-strategy scorecard (shrink/pause strategies losing after fees)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from src.config import BotSettings, ScorecardConfig
from src.data.database import Database
from src.data.models import CompletedTrade
from src.risk.strategy_scorecard import (
    VERDICT_KEEP,
    VERDICT_PAUSE,
    VERDICT_SHRINK,
    VERDICT_TOO_FEW,
    StrategyScorecard,
    score_strategies,
)


def _cfg(**overrides) -> ScorecardConfig:
    base = {"enabled": True, "min_trades": 10}
    base.update(overrides)
    return ScorecardConfig(**base)


def _rows(tag: str, pnls: list[float]) -> list[tuple[str, float]]:
    return [(tag, p) for p in pnls]


def test_too_few_trades_keeps_full_size():
    scores = score_strategies(_rows("directional", [-5.0] * 9), _cfg())
    assert scores["directional"].verdict == VERDICT_TOO_FEW
    assert scores["directional"].multiplier == 1.0


def test_confident_loser_is_paused():
    scores = score_strategies(_rows("directional", [-2.0, -3.0] * 10), _cfg())
    score = scores["directional"]
    assert score.verdict == VERDICT_PAUSE
    assert score.multiplier == 0.0
    assert score.ci_high < 0
    assert score.net_pnl == pytest.approx(-50.0)


def test_noisy_loser_is_shrunk_not_paused():
    # Mean is slightly negative but the range clearly spans zero
    scores = score_strategies(_rows("fomo", [10.0, -11.0] * 10), _cfg())
    score = scores["fomo"]
    assert score.verdict == VERDICT_SHRINK
    assert score.multiplier == 0.5
    assert score.ci_low < 0 < score.ci_high


def test_winner_keeps_full_size():
    scores = score_strategies(_rows("market_making", [1.0, 2.0, -0.5] * 10), _cfg())
    score = scores["market_making"]
    assert score.verdict == VERDICT_KEEP
    assert score.multiplier == 1.0
    assert score.win_rate == pytest.approx(2 / 3)


def test_strategies_scored_independently():
    rows = _rows("directional", [-2.0, -3.0] * 10) + _rows("certainty_scalp", [0.5] * 20)
    scores = score_strategies(rows, _cfg())
    assert scores["directional"].verdict == VERDICT_PAUSE
    assert scores["certainty_scalp"].verdict == VERDICT_KEEP


def test_multiplier_never_above_one():
    cfg = _cfg(shrink_multiplier=3.0, pause_multiplier=2.0)
    scores = score_strategies(
        _rows("a", [10.0, -11.0] * 10) + _rows("b", [-2.0, -3.0] * 10), cfg
    )
    assert scores["a"].multiplier == 1.0
    assert scores["b"].multiplier == 1.0


def test_disabled_scorecard_is_neutral():
    card = StrategyScorecard(ScorecardConfig(enabled=False))
    assert card.multiplier_for("directional") == 1.0


def test_default_config_is_off():
    assert BotSettings().scorecard.enabled is False


async def _insert(
    db: Database, tag: str, pnl: float, mode: str, exit_time: datetime, action: str = "settle"
) -> None:
    await db.insert_trade(
        CompletedTrade(
            order_id="o",
            market_ticker="KXBTC15M-TEST",
            side="yes",
            action=action,
            count=10,
            price_dollars=Decimal("0.50"),
            fees_dollars=Decimal("0.10"),
            pnl_dollars=Decimal(str(pnl)) if action != "buy" else None,
            entry_time=exit_time - timedelta(minutes=10),
            exit_time=exit_time if action != "buy" else None,
            strategy_tag=tag,
            mode=mode,
        )
    )


@pytest.fixture
async def db(tmp_path):
    database = Database(str(tmp_path / "bot.db"))
    await database.connect()
    yield database
    await database.close()


async def test_refresh_uses_only_current_mode_and_window(db):
    now = datetime.now(UTC)
    for _ in range(12):
        await _insert(db, "directional", -2.0, "paper", now - timedelta(hours=1))
        await _insert(db, "directional", -3.0, "paper", now - timedelta(hours=2))
        # Live trades and stale trades must not count against paper
        await _insert(db, "trend_continuation", -2.0, "live", now - timedelta(hours=1))
        await _insert(db, "settlement_ride", -2.0, "paper", now - timedelta(days=40))
        await _insert(db, "directional", 0.0, "paper", now, action="buy")
    await db.flush()

    card = StrategyScorecard(_cfg(lookback_days=14))
    assert await card.refresh(db, "paper") is True

    assert card.scores["directional"].closed_trades == 24
    assert card.multiplier_for("directional") == 0.0
    assert "trend_continuation" not in card.scores
    assert "settlement_ride" not in card.scores
    assert card.multiplier_for("trend_continuation") == 1.0

    # Not due again until refresh_seconds pass, unless the mode changes
    assert await card.refresh(db, "paper") is False
    assert await card.refresh(db, "live") is True
    assert card.multiplier_for("directional") == 1.0
    assert card.scores["trend_continuation"].closed_trades == 12


async def test_paused_strategy_returns_when_losses_age_out(db):
    now = datetime.now(UTC)
    for _ in range(12):
        await _insert(db, "directional", -2.0, "paper", now - timedelta(days=20))
        await _insert(db, "directional", -3.0, "paper", now - timedelta(days=20))
    await db.flush()

    card = StrategyScorecard(_cfg(lookback_days=30))
    await card.refresh(db, "paper")
    assert card.multiplier_for("directional") == 0.0

    fresh = StrategyScorecard(_cfg(lookback_days=14))
    await fresh.refresh(db, "paper")
    assert fresh.multiplier_for("directional") == 1.0
