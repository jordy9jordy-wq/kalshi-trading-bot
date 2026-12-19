#!/usr/bin/env python3
"""Scorecard of closed trades, net of fees.

By default it scores each strategy and shows what the bot's scorecard would do
about it (keep, shrink or pause). Two diagnostic splits are also available:

    --by move     bets with vs against the price move before entry
                  (needs the ticks table, which the bot fills while it runs)
    --by session  time of day the trade was entered (US Central)

Read-only. Usage:
    python scripts/strategy_scorecard.py [--db data/bot.db] [--mode paper|live]
        [--days 14] [--min-trades 30] [--by strategy|move|session]
        [--strategy directional] [--move-minutes 15] [--flat-pct 0.05]
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import ScorecardConfig  # noqa: E402
from src.features.feature_engine import FeatureEngine  # noqa: E402
from src.risk.strategy_scorecard import score_strategies  # noqa: E402
from src.risk.trade_breakdown import (  # noqa: E402
    MOVE_UNKNOWN,
    ClosedTrade,
    PriceHistory,
    label_by_move,
    label_by_session,
)


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _connect(db_path: str) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)


def fetch_trades(
    db_path: str, mode: str, days: int, strategy: str | None = None
) -> list[ClosedTrade]:
    """Closed trades for one mode and window, net P&L after fees."""
    conn = _connect(db_path)
    try:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(trades)")}
        query = (
            "SELECT market_ticker, side, entry_time, pnl_dollars, strategy_tag FROM trades "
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
        if strategy:
            query += " AND strategy_tag = ?"
            params.append(strategy)
        return [
            ClosedTrade(
                market_ticker=row[0],
                side=row[1],
                entry_time=_parse_time(row[2]),
                pnl_dollars=float(row[3]),
                strategy_tag=row[4] or "untagged",
            )
            for row in conn.execute(query, params)
        ]
    finally:
        conn.close()


def fetch_rows(db_path: str, mode: str, days: int) -> list[tuple[str, float]]:
    """Closed trades as (strategy_tag, net pnl) for one mode and window."""
    return [(t.strategy_tag, t.pnl_dollars) for t in fetch_trades(db_path, mode, days)]


def fetch_price_history(db_path: str) -> dict[str, PriceHistory]:
    """Spot price history per asset from the ticks table."""
    conn = _connect(db_path)
    try:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(ticks)")}
        if "asset" not in columns:
            return {}
        points: dict[str, list[tuple[datetime, float]]] = {}
        for asset, ts, price in conn.execute(
            "SELECT asset, timestamp, btc_price FROM ticks WHERE asset IS NOT NULL"
        ):
            points.setdefault(asset, []).append((_parse_time(ts), float(price)))
        return {asset: PriceHistory(pts) for asset, pts in points.items()}
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--db", default="data/bot.db")
    parser.add_argument("--mode", default="paper", choices=["paper", "live"])
    parser.add_argument("--days", type=int, default=14, help="0 = all history")
    parser.add_argument("--min-trades", type=int, default=30)
    parser.add_argument("--by", default="strategy", choices=["strategy", "move", "session"])
    parser.add_argument("--strategy", default=None, help="only this strategy tag")
    parser.add_argument(
        "--move-minutes", type=float, default=15.0, help="look-back for --by move"
    )
    parser.add_argument(
        "--flat-pct", type=float, default=0.05, help="moves under this %% count as flat"
    )
    args = parser.parse_args()

    config = ScorecardConfig(
        enabled=True, lookback_days=max(args.days, 1), min_trades=args.min_trades
    )
    trades = fetch_trades(args.db, args.mode, args.days, args.strategy)
    if not trades:
        print("No closed trades found for this mode and window.")
        return

    if args.by == "move":
        rows = label_by_move(
            trades,
            fetch_price_history(args.db),
            lambda ticker: FeatureEngine._extract_asset_symbol(ticker.upper()),
            lookback_minutes=args.move_minutes,
            flat_threshold=args.flat_pct / 100.0,
        )
        title = f"With vs against the prior {args.move_minutes:g}-minute move"
    elif args.by == "session":
        rows = label_by_session(trades)
        title = "By time of day entered"
    else:
        rows = [(t.strategy_tag, t.pnl_dollars) for t in trades]
        title = "Strategy scorecard"
    scores = score_strategies(rows, config)

    window = f"last {args.days} days" if args.days > 0 else "all history"
    only = f", {args.strategy} only" if args.strategy else ""
    print(f"{title} ({args.mode}, {window}{only}), P&L net of fees\n")
    show_verdict = args.by == "strategy"
    width = max(20, max(len(label) for label in scores) + 2)
    header = (
        f"{'group':{width}}{'closed':>7}{'win rate':>10}{'net $':>10}"
        f"{'avg $/trade':>13}{'95% range $/trade':>22}"
    )
    if show_verdict:
        header += f"{'size x':>8}  verdict"
    print(header)
    print("-" * len(header))
    ordering = (lambda s: s.net_pnl) if show_verdict else (lambda s: s.strategy)
    for score in sorted(scores.values(), key=ordering):
        ci = f"[{score.ci_low:.2f}, {score.ci_high:.2f}]"
        line = (
            f"{score.strategy:{width}}{score.closed_trades:>7}{score.win_rate:>10.1%}"
            f"{score.net_pnl:>10.2f}{score.mean_pnl:>13.3f}{ci:>22}"
        )
        if show_verdict:
            line += f"{score.multiplier:>8.2f}  {score.verdict}"
        print(line)
    total = sum(s.net_pnl for s in scores.values())
    print("-" * len(header))
    print(f"Total net ${total:.2f}")

    if not show_verdict:
        print(
            f"\nGroups under {args.min_trades} trades are too small to read. A difference "
            "counts only when the 95% ranges do not overlap."
        )
    if args.by == "move" and MOVE_UNKNOWN in scores:
        print(
            f"{scores[MOVE_UNKNOWN].closed_trades} trades have no price history: they were "
            "entered before tick logging was on, or less than "
            f"{args.move_minutes:g} minutes after the bot started."
        )


if __name__ == "__main__":
    main()
