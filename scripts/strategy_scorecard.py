#!/usr/bin/env python3
"""Per-strategy scorecard: net P&L after fees for each strategy, and what the
bot's scorecard would do about it (keep, shrink or pause).

Read-only. Usage:
    python scripts/strategy_scorecard.py [--db data/bot.db] [--mode paper|live]
        [--days 14] [--min-trades 30]
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import ScorecardConfig  # noqa: E402
from src.risk.strategy_scorecard import score_strategies  # noqa: E402


def fetch_rows(db_path: str, mode: str, days: int) -> list[tuple[str, float]]:
    """Closed trades as (strategy_tag, net pnl) for one mode and window."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(trades)")}
        query = (
            "SELECT strategy_tag, pnl_dollars FROM trades "
            "WHERE action != 'buy' AND pnl_dollars IS NOT NULL"
        )
        params: list = []
        if "mode" in columns:
            query += " AND mode = ?"
            params.append(mode)
        if days > 0:
            since = datetime.now(UTC) - timedelta(days=days)
            query += " AND COALESCE(exit_time, entry_time) >= ?"
            params.append(since.isoformat())
        return [(row[0], row[1]) for row in conn.execute(query, params)]
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="data/bot.db")
    parser.add_argument("--mode", default="paper", choices=["paper", "live"])
    parser.add_argument("--days", type=int, default=14, help="0 = all history")
    parser.add_argument("--min-trades", type=int, default=30)
    args = parser.parse_args()

    config = ScorecardConfig(
        enabled=True, lookback_days=max(args.days, 1), min_trades=args.min_trades
    )
    scores = score_strategies(fetch_rows(args.db, args.mode, args.days), config)
    if not scores:
        print("No closed trades found for this mode and window.")
        return

    window = f"last {args.days} days" if args.days > 0 else "all history"
    print(f"Strategy scorecard ({args.mode}, {window}), P&L net of fees\n")
    header = (
        f"{'strategy':20}{'closed':>7}{'win rate':>10}{'net $':>10}"
        f"{'avg $/trade':>13}{'95% range $/trade':>22}{'size x':>8}  verdict"
    )
    print(header)
    print("-" * len(header))
    for score in sorted(scores.values(), key=lambda s: s.net_pnl):
        ci = f"[{score.ci_low:.2f}, {score.ci_high:.2f}]"
        print(
            f"{score.strategy:20}{score.closed_trades:>7}{score.win_rate:>10.1%}"
            f"{score.net_pnl:>10.2f}{score.mean_pnl:>13.3f}{ci:>22}"
            f"{score.multiplier:>8.2f}  {score.verdict}"
        )
    total = sum(s.net_pnl for s in scores.values())
    print("-" * len(header))
    print(f"Total net ${total:.2f}")


if __name__ == "__main__":
    main()
