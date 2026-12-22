"""The report scripts and the backtest must print numbers that match what happened."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from backtest.backtester import Backtester
from scripts.calibration_report import fetch_calibration_data
from scripts.robustness_check import CONFIG_DIR, SETTINGS_FILES, build_sweeps, load_trades
from scripts.verify_trades import Exit, check_exit, parse_log, verify_trades
from src.config import load_settings

ROOT = Path(__file__).resolve().parents[1]
TICKER = "KXBTC15M-26DEC221200-00"

TRADES_TABLE = """
CREATE TABLE trades (
    market_ticker TEXT, side TEXT, action TEXT, count INTEGER, price_dollars REAL,
    fees_dollars REAL, pnl_dollars REAL, model_probability REAL,
    implied_probability REAL, strategy_tag TEXT, entry_time TEXT, exit_time TEXT, mode TEXT
)
"""


def _db(tmp_path: Path, rows: list[tuple], outcomes: list[tuple[str, str]]) -> str:
    path = tmp_path / "bot.db"
    with sqlite3.connect(path) as conn:
        conn.execute(TRADES_TABLE)
        conn.execute("CREATE TABLE outcomes (market_ticker TEXT, result TEXT)")
        conn.executemany(f"INSERT INTO trades VALUES ({','.join('?' * 13)})", rows)
        conn.executemany("INSERT INTO outcomes VALUES (?, ?)", outcomes)
    return str(path)


def _row(
    action: str, side: str = "yes", price: float = 0.45, pnl: float = 0.0, mode: str = "paper"
) -> tuple:
    return (
        TICKER, side, action, 10, price, 0.0, pnl, 0.6, 0.5,
        "trend_continuation", "2026-12-22T12:00:00", "2026-12-22T12:05:00", mode,
    )  # fmt: skip


class TestCalibrationReport:
    def test_stopped_out_trade_is_scored_on_the_market_result(self, tmp_path):
        """A stop-loss in a market that later settled our way was still a right call."""
        db = _db(tmp_path, [_row("buy"), _row("sell", pnl=-1.0)], [(TICKER, "yes")])
        rows = fetch_calibration_data(db)
        assert len(rows) == 1
        assert rows[0]["won"] == 1

    def test_partial_exits_count_as_one_position(self, tmp_path):
        rows = [_row("buy"), _row("sell"), _row("sell"), _row("settle")]
        assert len(fetch_calibration_data(_db(tmp_path, rows, [(TICKER, "no")]))) == 1

    def test_market_without_a_result_is_left_out(self, tmp_path):
        assert fetch_calibration_data(_db(tmp_path, [_row("sell")], [])) == []


class TestRobustnessCheck:
    def test_paper_and_live_trades_are_kept_apart(self, tmp_path):
        rows = [
            _row("buy"), _row("sell", pnl=-1.0),
            _row("buy", mode="live"), _row("sell", pnl=5.0, mode="live"),
        ]  # fmt: skip
        db = _db(tmp_path, rows, [])
        assert load_trades(db)["pnl_dollars"].tolist() == [-1.0]
        assert load_trades(db, "live")["pnl_dollars"].tolist() == [5.0]

    def test_exit_without_a_buy_is_reported_not_hidden(self, tmp_path, capsys):
        db = _db(tmp_path, [_row("buy"), _row("sell"), _row("sell", side="no")], [])
        assert len(load_trades(db)) == 1
        assert "1 of 2 exits have no saved buy" in capsys.readouterr().out

    def test_edge_uses_the_same_fee_as_the_entry_check(self, tmp_path):
        """Entries rest in the book and pay no fee, so 0.6 against 0.5 is a full 10 cents."""
        trades = load_trades(_db(tmp_path, [_row("buy"), _row("sell")], []))
        assert trades["net_edge"].tolist() == pytest.approx([0.10])

    @pytest.mark.parametrize("mode", ["paper", "live"])
    def test_baselines_come_from_the_settings_of_that_mode(self, mode):
        settings = load_settings(str(CONFIG_DIR / SETTINGS_FILES[mode]))
        kelly = next(s for s in build_sweeps(settings) if s.name == "kelly_fraction")
        assert kelly.baseline == {"paper": 0.25, "live": 0.20}[mode]


class TestVerifyTrades:
    def _exit(self, **changes: object) -> Exit:
        # 10 contracts, 45c to 50c: +$0.50, less the 17.5c taker exit fee
        fields = {
            "ticker": TICKER, "side": "yes", "count": 10, "entry_price": 0.45,
            "exit_type": "stop_loss", "logged_pnl": 0.325, "exit_price": 0.50,
            "logged_fee": 0.175, "entry_fees": 0.0,
        }  # fmt: skip
        return Exit(**{**fields, **changes})

    def test_correct_exit_passes(self):
        expected, problems = check_exit(self._exit())
        assert expected == pytest.approx(0.325)
        assert problems == []

    def test_missing_exit_fee_is_caught(self):
        """This is the mistake that hid $39.96 of fees in the Dec 18 to 22 paper run."""
        result = verify_trades({TICKER: 10}, [self._exit(logged_pnl=0.50, logged_fee=None)])
        assert len(result["errors"]) == 2

    def test_profit_that_does_not_match_the_prices_is_caught(self):
        assert verify_trades({TICKER: 10}, [self._exit(logged_pnl=3.0)])["errors"]

    def test_resting_fill_counts_as_bought(self, tmp_path):
        log = tmp_path / "bot.log"
        event = {"event": "resting_order_fill_detected", "ticker": TICKER, "filled": 7}
        log.write_text(json.dumps(event) + "\nnot json\n")
        assert parse_log(str(log)) == ({TICKER: 7}, [])


def test_log_summary_counts_stop_losses_in_the_total(tmp_path):
    """The summary printed +$159.80 for a losing run because it skipped stop-losses."""
    base = {"ticker": TICKER, "side": "yes", "count": 10, "entry_price": 0.45, "fee": 0.1}
    base["timestamp"] = "2026-12-22T12:00:00Z"
    events = [
        {**base, "event": "take_profit_executed", "exit_price": 0.6, "pnl": 1.5},
        {**base, "event": "stop_loss_executed", "exit_price": 0.2, "pnl": -2.5},
    ]
    log = tmp_path / "bot.log"
    log.write_text("\n".join(json.dumps(e) for e in events) + "\n")
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts/analyze_logs.py"), str(log)],
        capture_output=True, text=True, check=True, cwd=tmp_path,
    ).stdout  # fmt: skip
    assert "-1.00" in out


class TestBacktestWindows:
    def _candles(self, minutes: int = 46) -> pd.DataFrame:
        close = np.arange(minutes, dtype=float) + 100
        return pd.DataFrame({
            "timestamp": pd.date_range("2026-12-01", periods=minutes, freq="min", tz="UTC"),
            "open": close - 1, "high": close + 1, "low": close - 2, "close": close,
        })  # fmt: skip

    def _backtester(self) -> Backtester:
        settings = load_settings(str(ROOT / "config/settings.yaml"))
        return Backtester(settings)

    def test_strike_and_result_use_the_minute_average(self):
        window = self._backtester()._build_windows(self._candles())[0]
        assert window.strike == pytest.approx(99.5)
        assert window.btc_at_settlement == pytest.approx(114.5)

    def test_window_with_a_missing_minute_is_skipped(self):
        candles = self._candles()
        gap = candles.drop(index=20).reset_index(drop=True)
        assert len(self._backtester()._build_windows(candles)) == 3
        assert len(self._backtester()._build_windows(gap)) == 2

    def test_same_time_on_another_day_is_another_market(self, monkeypatch):
        """The model smooths per ticker, so yesterday's 12:15 must not leak into today's."""
        backtester = self._backtester()
        seen: list[str] = []
        real_predict = backtester._model.predict

        def predict(features, market_ticker=""):
            seen.append(market_ticker)
            return real_predict(features, market_ticker=market_ticker)

        monkeypatch.setattr(backtester._model, "predict", predict)
        candles = self._candles(2 * 24 * 60).assign(volume=1.0, taker_buy_volume=0.5)
        backtester.run(candles)
        assert len(set(seen)) > 96  # one day has 96 windows
