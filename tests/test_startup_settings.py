"""Which settings the bot starts with, and what it remembers from earlier today."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from pydantic import ValidationError

from src import bot as bot_module
from src.config import RiskConfig, StrategyConfig, load_settings
from src.dashboard.server import _reject_cross_site_posts
from src.risk.risk_manager import RiskManager


@pytest.mark.parametrize(
    ("argv", "mode", "daily_loss"),
    [
        ([], "paper", 3000.0),
        (["--dry-run"], "paper", 3000.0),
        (["--mode", "live"], "live", 30.0),
        (["--mode", "live", "-c", "config/settings.yaml"], "live", 3000.0),
    ],
)
def test_live_mode_starts_with_the_live_limits(monkeypatch, argv, mode, daily_loss):
    seen = []

    def stop_here(settings):
        seen.append(settings)
        raise SystemExit

    monkeypatch.setattr("sys.argv", ["kalshi-bot", *argv])
    monkeypatch.setattr(bot_module, "configure_logging", lambda _: None)
    monkeypatch.setattr(bot_module, "TradingBot", stop_here)
    with pytest.raises(SystemExit):
        bot_module.main()
    [settings] = seen
    assert settings.mode == mode
    assert settings.risk.max_daily_loss_dollars == daily_loss


def test_missing_settings_file_is_an_error():
    with pytest.raises(FileNotFoundError):
        load_settings("config/no-such-file.yaml")


def test_misspelled_setting_is_an_error():
    with pytest.raises(ValidationError):
        StrategyConfig(min_edge_treshold=0.05)


@pytest.mark.parametrize("path", ["config/settings.yaml", "config/settings.live.yaml"])
def test_both_settings_files_carry_the_entry_cap(path):
    assert load_settings(path).risk.max_entry_price == 0.50


def test_restored_losing_streak_keeps_its_cooldown():
    now = datetime.now(timezone.utc)
    risk = RiskManager(RiskConfig(max_consecutive_losses=3, cooldown_after_streak_minutes=30))
    pnls = ["5", "-1", "-2", "-3"]
    risk.restore_today(
        [(now - timedelta(minutes=10 - i), Decimal(p)) for i, p in enumerate(pnls)],
        entries_today=4,
    )
    assert risk.daily_pnl == Decimal("-1")
    assert risk.daily_pnl_peak == Decimal("5")
    assert risk.consecutive_losses == 3
    assert risk.trades_today == 4
    assert risk._cooldown_until > now


def test_restored_streak_starts_again_after_a_finished_cooldown():
    """Same rule as the running bot, which had 1 loss here, not 4."""
    now = datetime.now(timezone.utc)
    risk = RiskManager(RiskConfig(max_consecutive_losses=3, cooldown_after_streak_minutes=30))
    minutes_ago = [100, 99, 98, 2]
    risk.restore_today([(now - timedelta(minutes=m), Decimal("-1")) for m in minutes_ago], 4)
    assert risk.consecutive_losses == 1
    assert risk._cooldown_until is None
    assert risk.daily_pnl == Decimal("-4")


def test_restored_streak_runs_on_past_midnight():
    now = datetime.now(timezone.utc)
    risk = RiskManager(RiskConfig(max_consecutive_losses=3, cooldown_after_streak_minutes=30))
    closed = [(now - timedelta(minutes=m), Decimal("-1")) for m in (15, 10, 5)]
    risk.restore_today(closed, 0, day_start=now - timedelta(minutes=7))
    assert risk.daily_pnl == Decimal("-1")
    assert risk.consecutive_losses == 3
    assert risk._cooldown_until > now


@pytest.mark.parametrize(
    ("origin", "status"),
    [(None, 200), ("same", 200), ("https://evil.example", 403), ("null", 403)],
)
async def test_other_websites_cannot_flip_dashboard_switches(origin, status):
    async def ok(_request):
        return web.Response()

    app = web.Application(middlewares=[_reject_cross_site_posts])
    app.router.add_post("/api/toggle-trading", ok)
    async with TestClient(TestServer(app)) as client:
        if origin == "same":
            origin = str(client.make_url("")).rstrip("/")
        headers = {"Origin": origin} if origin else {}
        resp = await client.post("/api/toggle-trading", headers=headers)
        assert resp.status == status
