"""Tests for the with/against-move and time-of-day trade breakdowns and tick logging."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.bot import TradingBot
from src.config import DatabaseConfig
from src.data.database import TICK_EXTRA_COLUMNS, Database
from src.data.models import CompletedTrade
from src.risk.trade_breakdown import (
    MOVE_AGAINST,
    MOVE_FLAT,
    MOVE_UNKNOWN,
    MOVE_WITH,
    ClosedTrade,
    PriceHistory,
    classify_move,
    label_by_move,
    label_by_session,
    session_bucket,
)

T0 = datetime(2026, 12, 14, 15, 0, tzinfo=UTC)  # 9:00 AM Central
REPO = Path(__file__).resolve().parent.parent


def _asset(ticker: str) -> str:
    return "BTC" if "BTC" in ticker.upper() else "ETH"


def test_classify_move_with_and_against():
    assert classify_move("yes", 100.0, 101.0) == MOVE_WITH
    assert classify_move("no", 100.0, 101.0) == MOVE_AGAINST
    assert classify_move("no", 100.0, 99.0) == MOVE_WITH
    assert classify_move("yes", 100.0, 99.0) == MOVE_AGAINST


def test_classify_move_flat_and_unknown():
    assert classify_move("yes", 100.0, 100.01) == MOVE_FLAT
    assert classify_move("yes", None, 100.0) == MOVE_UNKNOWN
    assert classify_move("yes", 100.0, None) == MOVE_UNKNOWN


def test_price_history_uses_latest_price_at_or_before():
    history = PriceHistory([(T0, 100.0), (T0 + timedelta(seconds=10), 101.0)])
    assert history.price_at(T0 + timedelta(seconds=5)) == 100.0
    assert history.price_at(T0 + timedelta(seconds=10)) == 101.0
    assert history.price_at(T0 - timedelta(seconds=1)) is None


def test_price_history_rejects_stale_price():
    """No look-ahead and no stale fill: a gap longer than the limit gives None."""
    history = PriceHistory([(T0, 100.0)])
    assert history.price_at(T0 + timedelta(minutes=5)) is None


def test_label_by_move_splits_trades():
    history = {
        "BTC": PriceHistory(
            [(T0, 47000.0), (T0 + timedelta(minutes=15), 47100.0)]
        )
    }
    entry = T0 + timedelta(minutes=15)
    trades = [
        ClosedTrade("KXBTC15M-A", "no", entry, -4.0),  # bet down after a rise
        ClosedTrade("KXBTC15M-B", "yes", entry, 3.0),  # bet up after a rise
        ClosedTrade("KXETH15M-C", "yes", entry, 1.0),  # no ETH history
        ClosedTrade("KXBTC15M-D", "yes", T0, 2.0),  # nothing 15 min earlier
    ]
    rows = label_by_move(trades, history, _asset)
    assert rows == [
        (MOVE_AGAINST, -4.0),
        (MOVE_WITH, 3.0),
        (MOVE_UNKNOWN, 1.0),
        (MOVE_UNKNOWN, 2.0),
    ]


def test_session_bucket_uses_central_time():
    assert session_bucket(T0).startswith("08:30-11:00 CT")  # 9:00 AM CT
    assert session_bucket(datetime(2026, 12, 14, 14, 29, tzinfo=UTC)).startswith("07:00-08:30")
    assert session_bucket(datetime(2026, 12, 14, 14, 30, tzinfo=UTC)).startswith("08:30-11:00")
    assert session_bucket(datetime(2026, 12, 15, 5, 59, 59, 999999, tzinfo=UTC)).startswith(
        "18:00-24:00"
    )
    # Daylight time: 13:30 UTC in July is 8:30 AM CDT
    assert session_bucket(datetime(2026, 7, 14, 13, 30, tzinfo=UTC)).startswith("08:30-11:00")


def test_label_by_session():
    trades = [ClosedTrade("KXBTC15M-A", "yes", T0, 1.5)]
    assert label_by_session(trades) == [(session_bucket(T0), 1.5)]


@pytest.fixture
async def db(tmp_path):
    database = Database(str(tmp_path / "bot.db"))
    await database.connect()
    yield database
    await database.close()


async def test_tick_columns_exist_and_round_trip(db):
    await db.insert_tick(
        timestamp=T0,
        btc_price=47000.0,
        kalshi_yes_bid=0.48,
        kalshi_yes_ask=0.51,
        market_ticker="KXBTC15M-A",
        asset="BTC",
        kalshi_no_bid=0.49,
        yes_bid_depth=320.0,
        no_bid_depth=150.0,
        yes_top_qty=40.0,
        no_top_qty=25.0,
        time_to_expiry=600.0,
    )
    await db.flush()
    cursor = await db._db.execute(
        "SELECT asset, yes_bid_depth, no_bid_depth, yes_top_qty, time_to_expiry FROM ticks"
    )
    assert await cursor.fetchone() == ("BTC", 320.0, 150.0, 40.0, 600.0)


async def test_tick_migration_upgrades_old_database(tmp_path):
    """A ticks table from before this change gains the new columns in place."""
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE ticks (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT NOT NULL, "
        "btc_price REAL NOT NULL, btc_volume REAL, kalshi_yes_bid REAL, kalshi_yes_ask REAL, "
        "kalshi_spread REAL, market_ticker TEXT, created_at TEXT)"
    )
    conn.execute("INSERT INTO ticks (timestamp, btc_price) VALUES ('2026-01-01T00:00:00', 1.0)")
    conn.commit()
    conn.close()

    database = Database(str(path))
    await database.connect()
    cursor = await database._db.execute("PRAGMA table_info(ticks)")
    columns = {row[1] for row in await cursor.fetchall()}
    cursor = await database._db.execute("SELECT COUNT(*) FROM ticks")
    assert (await cursor.fetchone())[0] == 1
    await database.close()
    assert {name for name, _ in TICK_EXTRA_COLUMNS} <= columns


def _fake_bot(db: Database, interval: float) -> SimpleNamespace:
    return SimpleNamespace(
        _settings=SimpleNamespace(database=DatabaseConfig(tick_log_interval_seconds=interval)),
        _db=db,
        _last_tick_logged={},
    )


async def test_log_tick_writes_depth_and_throttles(db, sample_snapshot):
    bot = _fake_bot(db, interval=10)
    await TradingBot._log_tick(bot, sample_snapshot)
    # 4 seconds later: inside the interval, skipped
    await TradingBot._log_tick(
        bot, sample_snapshot.model_copy(update={"timestamp": sample_snapshot.timestamp
                                                + timedelta(seconds=4)})
    )
    # 12 seconds later: logged
    await TradingBot._log_tick(
        bot, sample_snapshot.model_copy(update={"timestamp": sample_snapshot.timestamp
                                                + timedelta(seconds=12)})
    )
    await db.flush()
    cursor = await db._db.execute(
        "SELECT asset, btc_price, yes_bid_depth, no_bid_depth, time_to_expiry FROM ticks"
    )
    rows = await cursor.fetchall()
    assert len(rows) == 2
    ob = sample_snapshot.orderbook
    assert rows[0] == (
        "BTC",
        float(sample_snapshot.spot_price),
        ob.yes_bid_depth,
        ob.no_bid_depth,
        sample_snapshot.time_to_expiry_seconds,
    )


async def test_log_tick_off_when_interval_zero(db, sample_snapshot):
    await TradingBot._log_tick(_fake_bot(db, interval=0), sample_snapshot)
    await db.flush()
    cursor = await db._db.execute("SELECT COUNT(*) FROM ticks")
    assert (await cursor.fetchone())[0] == 0


async def test_log_tick_never_raises(sample_snapshot):
    """A broken database must not interrupt the strategy cycle."""

    class Broken:
        async def insert_tick(self, **_):
            raise RuntimeError("disk full")

    await TradingBot._log_tick(_fake_bot(Broken(), interval=10), sample_snapshot)


async def test_scorecard_script_by_move_and_session(db, tmp_path):
    """End to end: the script reads trades and ticks and prints both splits."""
    now = datetime.now(UTC).replace(microsecond=0)
    entry = now - timedelta(hours=1)
    for minutes, price in ((-15, 47000.0), (0, 47100.0)):
        await db.insert_tick(
            timestamp=entry + timedelta(minutes=minutes), btc_price=price, asset="BTC"
        )
    for side, pnl in (("no", -4.0), ("no", -3.0), ("yes", 2.5)):
        await db.insert_trade(
            CompletedTrade(
                order_id="settlement",
                market_ticker="KXBTC15M-A",
                side=side,
                action="settle",
                count=10,
                price_dollars=Decimal("0.50"),
                fees_dollars=Decimal("0"),
                pnl_dollars=Decimal(str(pnl)),
                entry_time=entry,
                exit_time=now,
                mode="paper",
            )
        )
    await db.flush()
    await db._db.commit()

    def run(*extra: str) -> str:
        result = subprocess.run(
            [sys.executable, "scripts/strategy_scorecard.py", "--db", str(tmp_path / "bot.db"),
             "--min-trades", "1", *extra],
            cwd=REPO, capture_output=True, text=True, check=True,
        )
        return result.stdout

    by_move = run("--by", "move")
    against = next(line for line in by_move.splitlines() if line.startswith(MOVE_AGAINST))
    with_move = next(line for line in by_move.splitlines() if line.startswith(MOVE_WITH))
    assert against.split()[3] == "2" and "-7.00" in against
    assert with_move.split()[3] == "1" and "2.50" in with_move

    by_session = run("--by", "session")
    assert "CT" in by_session and "Total net $-4.50" in by_session
    assert "Strategy scorecard" in run()


async def test_log_tick_records_spot_source(db, sample_snapshot):
    snap = sample_snapshot.model_copy(update={"spot_source": "secondary"})
    await TradingBot._log_tick(_fake_bot(db, interval=10), snap)
    await db.flush()
    cursor = await db._db.execute("SELECT spot_source FROM ticks")
    assert [row[0] for row in await cursor.fetchall()] == ["secondary"]
