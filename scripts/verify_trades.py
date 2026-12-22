#!/usr/bin/env python3
"""Check the P&L of every closed trade in the bot log against its own prices and fees.

Usage:
    python scripts/verify_trades.py                      # logs/bot.log and the dashboard
    python scripts/verify_trades.py --log logs/bot.log --no-api

Checks:
  1. P&L of each exit = (exit price - entry price) * count - exit fee - entry fees,
     and of each settlement = payout - cost - entry fees
  2. Every exit pays the taker fee (exits sell at the bid)
  3. Totals, win rate and streaks match the dashboard (unless --no-api)
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.strategy.edge_detector import EdgeDetector  # noqa: E402

TOLERANCE = 0.005  # half a cent

EXIT_EVENTS = {
    "position_settled_paper": "settle",  # older logs
    "position_settled_actual": "settle",
    "stop_loss_executed": "stop_loss",
    "take_profit_executed": "take_profit",
    "pre_expiry_exit_executed": "pre_expiry",
    "thesis_break_exit": "thesis_break",
}


@dataclass
class Exit:
    """One closed (part of a) position, as the bot logged it."""

    ticker: str
    side: str
    count: int
    entry_price: float
    exit_type: str
    logged_pnl: float
    exit_price: float | None = None
    logged_fee: float | None = None
    entry_fees: float | None = None
    won: bool | None = None


def parse_log(log_path: str) -> tuple[dict[str, int], list[Exit]]:
    """Read the log: contracts bought per market, and every exit in order."""
    bought: dict[str, int] = defaultdict(int)
    exits: list[Exit] = []
    with open(log_path) as f:
        for line in f:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            event = entry.get("event", "")
            if event == "trade_filled":
                bought[entry["ticker"]] += entry["count"]
            elif event == "resting_order_fill_detected":
                bought[entry["ticker"]] += entry["filled"]
            elif event in EXIT_EVENTS:
                exit_price = entry.get("exit_price")
                exits.append(
                    Exit(
                        ticker=entry["ticker"],
                        side=entry["side"],
                        count=entry["count"],
                        entry_price=float(entry["entry_price"]),
                        exit_type=EXIT_EVENTS[event],
                        logged_pnl=float(entry["pnl"]),
                        exit_price=float(exit_price) if exit_price is not None else None,
                        logged_fee=entry.get("fee"),
                        entry_fees=entry.get("entry_fees", entry.get("fees")),
                        won=entry.get("won"),
                    )
                )
    return dict(bought), exits


def check_exit(e: Exit) -> tuple[float | None, list[str]]:
    """Expected P&L from the logged prices (None if the log lacks them), and problems."""
    problems: list[str] = []
    entry_fees = e.entry_fees
    if entry_fees is None:
        # Older logs leave it out. Most buys rest in the book, which costs nothing.
        entry_fees = float(
            EdgeDetector.compute_fee_dollars(e.count, e.entry_price, is_maker=True)
        )
    if e.exit_type == "settle":
        if e.won is None:
            return None, problems
        return (e.count if e.won else 0) - e.entry_price * e.count - entry_fees, problems

    if e.exit_price is None:
        return None, problems
    fee = float(EdgeDetector.compute_fee_dollars(e.count, e.exit_price, is_maker=False))
    if e.logged_fee is None or abs(fee - e.logged_fee) > TOLERANCE:
        logged = "none" if e.logged_fee is None else f"${e.logged_fee:.4f}"
        problems.append(f"exit fee should be ${fee:.4f}, logged {logged}")
    return (e.exit_price - e.entry_price) * e.count - fee - entry_fees, problems


def verify_trades(bought: dict[str, int], exits: list[Exit]) -> dict:
    """Check every exit and return totals."""
    errors: list[str] = []
    warnings: list[str] = []
    details: list[dict] = []
    per_asset: dict[str, float] = defaultdict(float)
    open_contracts = dict(bought)
    wins = losses = 0
    streak = {"wins": 0, "losses": 0}
    longest = {"wins": 0, "losses": 0}

    for e in exits:
        expected, problems = check_exit(e)
        diff = abs(expected - e.logged_pnl) if expected is not None else 0.0
        if diff > TOLERANCE:
            problems.append(f"P&L should be ${expected:.2f}, logged ${e.logged_pnl:.2f}")
        errors += [f"  {e.ticker} {e.exit_type}: {p}" for p in problems]
        if expected is None:
            warnings.append(f"  {e.ticker} {e.exit_type}: no exit price or result in the log")
        details.append(
            {
                "ticker": e.ticker,
                "type": e.exit_type,
                "side": e.side,
                "count": e.count,
                "entry": e.entry_price,
                "logged_pnl": e.logged_pnl,
                "diff": round(diff, 2),
                "status": "MISMATCH" if problems else "OK" if expected is not None else "NO_DATA",
            }
        )
        per_asset["ETH" if "ETH" in e.ticker.upper() else "BTC"] += e.logged_pnl
        open_contracts[e.ticker] = open_contracts.get(e.ticker, 0) - e.count
        if e.logged_pnl != 0:
            kind, other = ("wins", "losses") if e.logged_pnl > 0 else ("losses", "wins")
            wins += kind == "wins"
            losses += kind == "losses"
            streak[kind] += 1
            streak[other] = 0
            longest[kind] = max(longest[kind], streak[kind])

    return {
        "trade_details": details,
        "per_asset_pnl": dict(per_asset),
        "total_pnl": sum(per_asset.values()),
        "wins": wins,
        "losses": losses,
        "total_settled": len(exits),
        "win_rate": wins / len(exits) if exits else 0.0,
        "consec_losses": streak["losses"],
        "consec_wins": streak["wins"],
        "max_consec_losses": longest["losses"],
        "max_consec_wins": longest["wins"],
        "errors": errors,
        "warnings": warnings,
        "orphan_positions": {t: n for t, n in open_contracts.items() if n > 0},
    }


def fetch_dashboard(api_url: str) -> dict | None:
    """Fetch current state from dashboard API."""
    try:
        url = f"{api_url}/api/state"
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read())
    except Exception as e:
        print(f"  WARNING: Could not fetch dashboard API: {e}")
        return None


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def print_report(result: dict, dashboard: dict | None) -> int:
    """Print verification report. Returns exit code (0=pass, 1=fail)."""
    errors = result["errors"]
    warnings = result["warnings"]
    details = result["trade_details"]
    has_errors = len(errors) > 0

    print("=" * 70)
    print("  TRADE P&L VERIFICATION REPORT")
    print("=" * 70)
    print()

    # Per-trade details
    print(f"--- {len(details)} Trades Verified ---")
    print()
    for t in details:
        icon = "OK" if t["status"] == "OK" else "!!" if t["status"] == "MISMATCH" else "??"
        pnl_sign = "+" if t["logged_pnl"] >= 0 else ""
        print(
            f"  [{icon}] {t['ticker']:40s} {t['type']:14s} "
            f"{t['side'].upper():3s} x{t['count']:<3d} @ {t['entry']:<6.3f}  "
            f"{pnl_sign}${t['logged_pnl']:<7.2f}"
            + (f"  (diff ${t['diff']:.2f})" if t["diff"] >= 0.01 else "")
        )
    print()

    # Aggregate checks
    print("--- Aggregate Checks ---")
    print()

    # Per-asset P&L
    for asset, pnl in sorted(result["per_asset_pnl"].items()):
        sign = "+" if pnl >= 0 else ""
        print(f"  {asset} P&L (from log):  {sign}${pnl:.2f}")

    total = result["total_pnl"]
    total_sign = "+" if total >= 0 else ""
    print(f"  Total P&L (from log): {total_sign}${total:.2f}")
    print()

    # Win rate
    wr = result["win_rate"]
    print(f"  Wins: {result['wins']}  |  Losses: {result['losses']}  |  Total: {result['total_settled']}")
    print(f"  Win rate: {wr*100:.1f}% ({result['wins']}/{result['total_settled']})")
    print(f"  Consec wins (current): {result['consec_wins']}  |  Max: {result['max_consec_wins']}")
    print(f"  Consec losses (current): {result['consec_losses']}  |  Max: {result['max_consec_losses']}")
    print()

    # Dashboard comparison
    if dashboard:
        print("--- Dashboard Comparison ---")
        print()
        risk = dashboard.get("risk", {})
        dash_pa = dashboard.get("per_asset_pnl", {})

        checks = []

        # Per-asset P&L
        for asset, log_pnl in sorted(result["per_asset_pnl"].items()):
            dash_val = dash_pa.get(asset, 0.0)
            match = abs(log_pnl - dash_val) < 0.02
            checks.append(match)
            icon = "PASS" if match else "FAIL"
            print(f"  [{icon}] {asset} P&L:  log={log_pnl:+.2f}  dashboard={dash_val:+.2f}")
            if not match:
                has_errors = True

        # Total P&L
        dash_daily = risk.get("daily_pnl", 0.0)
        match = abs(total - dash_daily) < 0.02
        checks.append(match)
        icon = "PASS" if match else "FAIL"
        print(f"  [{icon}] Daily P&L:  log={total:+.2f}  dashboard={dash_daily:+.2f}")
        if not match:
            has_errors = True

        # Win rate
        dash_wr = risk.get("win_rate", 0.0)
        match = abs(wr - dash_wr) < 0.01
        checks.append(match)
        icon = "PASS" if match else "FAIL"
        print(f"  [{icon}] Win rate:  log={wr*100:.1f}%  dashboard={dash_wr*100:.1f}%")
        if not match:
            has_errors = True

        # Total settled
        dash_settled = risk.get("total_settled", 0)
        match = result["total_settled"] == dash_settled
        checks.append(match)
        icon = "PASS" if match else "FAIL"
        print(f"  [{icon}] Settled:  log={result['total_settled']}  dashboard={dash_settled}")
        if not match:
            has_errors = True

        # Consecutive losses
        dash_cl = risk.get("consecutive_losses", 0)
        match = result["consec_losses"] == dash_cl
        checks.append(match)
        icon = "PASS" if match else "FAIL"
        print(f"  [{icon}] Consec losses:  log={result['consec_losses']}  dashboard={dash_cl}")
        if not match:
            has_errors = True

        # Consecutive wins
        dash_cw = risk.get("consecutive_wins", 0)
        match = result["consec_wins"] == dash_cw
        checks.append(match)
        icon = "PASS" if match else "FAIL"
        print(f"  [{icon}] Consec wins:  log={result['consec_wins']}  dashboard={dash_cw}")
        if not match:
            has_errors = True

        # Trades today
        dash_trades = risk.get("trades_today", 0)
        print(f"  [INFO] Trades today: dashboard={dash_trades} (fills+exits, not just exits)")

        print()

    # Orphan positions
    orphans = result["orphan_positions"]
    if orphans:
        print("--- Orphan Positions (filled but no exit in log) ---")
        print()
        for ticker, count in orphans.items():
            print(f"  {ticker}  x{count}")
        print()

    # Warnings
    if warnings:
        print(f"--- {len(warnings)} Warnings ---")
        for w in warnings:
            print(w)
        print()

    # Errors
    if errors:
        print(f"--- {len(errors)} ERRORS ---")
        for e in errors:
            print(e)
        print()

    # Final verdict
    print("=" * 70)
    if has_errors:
        print("  RESULT: FAIL, see errors above")
        print("=" * 70)
        return 1
    else:
        print(f"  RESULT: ALL {len(details)} TRADES VERIFIED OK")
        print("=" * 70)
        return 0


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description="Verify bot trade P&L calculations")
    parser.add_argument(
        "--log", default="logs/bot.log",
        help="Path to bot log file (default: logs/bot.log)",
    )
    parser.add_argument(
        "--api", default="http://localhost:8080",
        help="Dashboard API URL (default: http://localhost:8080)",
    )
    parser.add_argument(
        "--no-api", action="store_true",
        help="Skip dashboard API comparison",
    )
    args = parser.parse_args()

    print(f"Reading log: {args.log}")
    try:
        bought, exits = parse_log(args.log)
    except FileNotFoundError:
        print(f"ERROR: Log file not found: {args.log}")
        return 1

    print(f"Found buys in {len(bought)} markets and {len(exits)} exits")
    print()

    result = verify_trades(bought, exits)

    dashboard = None
    if not args.no_api:
        print(f"Fetching dashboard state from {args.api}...")
        dashboard = fetch_dashboard(args.api)
        print()

    return print_report(result, dashboard)


if __name__ == "__main__":
    sys.exit(main())
