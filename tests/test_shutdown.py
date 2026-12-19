"""Shutdown must always run cleanup, even after the signal handler fires."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

from src.bot import TradingBot
from src.data.database import Database
from src.data.models import PredictionResult


async def test_start_runs_shutdown_after_signal_cancels_it():
    bot = TradingBot.__new__(TradingBot)
    bot._running = False
    bot._shutdown_started = False
    started = asyncio.Event()

    async def fake_run():
        bot._running = True
        started.set()
        await asyncio.sleep(3600)

    bot._run = fake_run
    bot.shutdown = AsyncMock()

    task = asyncio.create_task(bot.start())
    await started.wait()
    bot._running = False  # what _handle_signal does before cancelling tasks
    task.cancel()
    await task
    bot.shutdown.assert_awaited_once()


async def test_shutdown_not_skipped_when_running_flag_already_cleared():
    bot = TradingBot.__new__(TradingBot)
    bot._running = False  # cleared by the signal handler
    bot._shutdown_started = False
    # First statements of shutdown() must set the guard rather than return early
    try:
        await TradingBot.shutdown(bot)
    except AttributeError:
        pass  # bare instance has no components; reaching them proves no early return
    assert bot._shutdown_started is True


async def test_database_close_commits_pending_writes(tmp_path):
    path = str(tmp_path / "bot.db")
    db = Database(path)
    await db.connect()
    pred = PredictionResult(probability_yes=0.6, confidence=0.5, model_name="m")
    await db.insert_prediction("T", pred, 0.5, 0.1)  # no flush
    await db.close()

    db2 = Database(path)
    await db2.connect()
    cur = await db2._db.execute("SELECT COUNT(*) FROM predictions")
    assert (await cur.fetchone())[0] == 1
    await db2.close()
