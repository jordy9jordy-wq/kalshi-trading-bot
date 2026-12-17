"""Per-strategy scorecard: shrink or pause strategies that lose after fees.

The trades table already holds every closed trade with ``pnl_dollars`` net of
entry and exit fees and the ``strategy_tag`` that opened it. This module turns
that history into a size multiplier per strategy:

* too few closed trades in the window  -> 1.0 (no opinion yet)
* average net P&L per trade <= 0       -> ``shrink_multiplier``
* losing with ~95% confidence          -> ``pause_multiplier``
* otherwise                            -> 1.0

Multipliers never exceed 1.0, so the scorecard can only reduce risk. The
window is time-based, so a paused strategy comes back once its losing trades
age out, which gives it a fresh, full-size probe instead of a permanent ban.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import structlog

from src.config import ScorecardConfig

if TYPE_CHECKING:
    from src.data.database import Database

logger = structlog.get_logger()

VERDICT_TOO_FEW = "too_few_trades"
VERDICT_KEEP = "keep"
VERDICT_SHRINK = "shrink"
VERDICT_PAUSE = "pause"


@dataclass(frozen=True)
class StrategyScore:
    """Net-of-fees record of one strategy over the lookback window."""

    strategy: str
    closed_trades: int
    win_rate: float
    net_pnl: float
    mean_pnl: float
    ci_low: float
    ci_high: float
    verdict: str
    multiplier: float


def score_strategies(
    rows: list[tuple[str, float]], config: ScorecardConfig
) -> dict[str, StrategyScore]:
    """Score each strategy from ``(strategy_tag, net_pnl_dollars)`` rows."""
    by_strategy: dict[str, list[float]] = {}
    for tag, pnl in rows:
        if pnl is None:
            continue
        by_strategy.setdefault(tag or "untagged", []).append(float(pnl))

    scores: dict[str, StrategyScore] = {}
    for tag, pnls in by_strategy.items():
        n = len(pnls)
        net = sum(pnls)
        mean = net / n
        wins = sum(1 for p in pnls if p > 0)
        if n >= 2:
            var = sum((p - mean) ** 2 for p in pnls) / (n - 1)
            half_width = 1.96 * math.sqrt(var / n)
        else:
            half_width = float("inf")
        ci_low, ci_high = mean - half_width, mean + half_width

        if n < config.min_trades:
            verdict, mult = VERDICT_TOO_FEW, 1.0
        elif ci_high < 0:
            verdict, mult = VERDICT_PAUSE, config.pause_multiplier
        elif mean <= 0:
            verdict, mult = VERDICT_SHRINK, config.shrink_multiplier
        else:
            verdict, mult = VERDICT_KEEP, 1.0

        scores[tag] = StrategyScore(
            strategy=tag,
            closed_trades=n,
            win_rate=wins / n,
            net_pnl=net,
            mean_pnl=mean,
            ci_low=ci_low,
            ci_high=ci_high,
            verdict=verdict,
            multiplier=max(0.0, min(1.0, mult)),
        )
    return scores


class StrategyScorecard:
    """Holds the latest per-strategy scores and answers sizing questions."""

    def __init__(self, config: ScorecardConfig):
        self._config = config
        self._scores: dict[str, StrategyScore] = {}
        self._last_refresh: datetime | None = None
        self._mode: str | None = None

    @property
    def scores(self) -> dict[str, StrategyScore]:
        return dict(self._scores)

    def multiplier_for(self, signal_type: str) -> float:
        """Size multiplier for a strategy (1.0 when disabled or unknown)."""
        if not self._config.enabled:
            return 1.0
        score = self._scores.get(signal_type)
        return score.multiplier if score is not None else 1.0

    def reset(self) -> None:
        """Forget all scores (e.g. after a paper/live mode switch)."""
        self._scores = {}
        self._last_refresh = None
        self._mode = None

    async def refresh(self, db: Database, mode: str, force: bool = False) -> bool:
        """Recompute scores from the trades table when the refresh is due.

        Only trades from the current mode count, so paper results never
        throttle live trading or the other way round. Returns True when the
        scores were recomputed.
        """
        if not self._config.enabled:
            return False
        now = datetime.now(UTC)
        due = (
            force
            or self._last_refresh is None
            or self._mode != mode
            or (now - self._last_refresh).total_seconds() >= self._config.refresh_seconds
        )
        if not due:
            return False

        since = now - timedelta(days=self._config.lookback_days)
        rows = await db.get_closed_trade_pnls(mode=mode, since=since)
        new_scores = score_strategies(rows, self._config)

        for tag, score in new_scores.items():
            old = self._scores.get(tag)
            if old is None or old.verdict != score.verdict:
                logger.info(
                    "strategy_scorecard_verdict",
                    strategy=tag,
                    verdict=score.verdict,
                    multiplier=score.multiplier,
                    closed_trades=score.closed_trades,
                    net_pnl=round(score.net_pnl, 2),
                    mean_pnl=round(score.mean_pnl, 4),
                    mode=mode,
                )
        self._scores = new_scores
        self._last_refresh = now
        self._mode = mode
        return True
