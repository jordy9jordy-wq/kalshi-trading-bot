"""Failed-strategy blocklist: only removes entries, off by default, reads a frozen snapshot."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.config import StrategyConfig
from src.strategy.wiki_blocklist import load_wiki_blocklist

ROOT = Path(__file__).resolve().parent.parent


def _builder():
    spec = importlib.util.spec_from_file_location("build_wiki_blocklist", ROOT / "scripts/build_wiki_blocklist.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sig(signal_type: str, action: str = "buy") -> SimpleNamespace:
    return SimpleNamespace(signal_type=signal_type, action=action)


def _snapshot(tmp_path: Path, bot_ids: list[str]) -> Path:
    path = tmp_path / "2026-12-18.json"
    path.write_text(json.dumps({"snapshot_date": "2026-12-18", "blocked": {"lab": ["fvg"], "bot": bot_ids}}))
    return path


def test_flag_is_off_by_default():
    assert StrategyConfig().wiki_blocklist_enabled is False


def test_only_buys_of_blocked_strategies_are_dropped(tmp_path):
    bl = load_wiki_blocklist(_snapshot(tmp_path, ["fomo"]))
    signals = [_sig("fomo"), _sig("fomo", "sell"), _sig("directional"), _sig("market_making")]
    kept, dropped = bl.split(signals)
    assert dropped == [signals[0]]
    assert kept == signals[1:]  # same objects, same order: nothing is re-sided, re-sized or re-weighted


def test_snapshot_id_names_the_date_and_the_exact_file(tmp_path):
    a = load_wiki_blocklist(_snapshot(tmp_path, ["fomo"]))
    b = load_wiki_blocklist(_snapshot(tmp_path, []))
    assert a.snapshot_id.startswith("2026-12-18:")
    assert a.snapshot_id != b.snapshot_id


def test_missing_or_malformed_snapshot_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_wiki_blocklist(tmp_path / "nope.json")
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"snapshot_date": "2026-12-18", "blocked": {"bot": "fomo"}}))
    with pytest.raises(ValueError):
        load_wiki_blocklist(bad)


def test_shipped_snapshot_loads_and_blocks_no_strategy_of_this_bot():
    path = ROOT / StrategyConfig().wiki_blocklist_snapshot
    assert load_wiki_blocklist(path).blocked == frozenset()
    assert "fvg" in load_wiki_blocklist(path, system="lab").blocked


def test_builder_blocks_only_failed_pages_with_a_t1_file_that_exists(tmp_path):
    pages = tmp_path / "bot/wiki/strategies"
    pages.mkdir(parents=True)
    (tmp_path / "bot/raw/backtests").mkdir(parents=True)
    (tmp_path / "bot/raw/backtests/V5.md").write_text("report")
    page = "---\ntype: strategy\nstatus: {status}\nupdated: 2026-12-17\n---\n\n# Name (`{sid}`)\n\n{link}\n"
    (pages / "a.md").write_text(page.format(status="failed", sid="a", link="[[bot/raw/backtests/V5|V5]]"))
    (pages / "b.md").write_text(page.format(status="failed", sid="b", link="[[bot/raw/backtests/GONE|x]]"))
    (pages / "c.md").write_text(page.format(status="unproven", sid="c", link="[[bot/raw/backtests/V5|V5]]"))
    snap = _builder().build(tmp_path, {"a": ["fomo"], "c": ["directional"]}, "2026-12-18")
    assert snap["blocked"] == {"lab": ["a"], "bot": ["fomo"]}
    assert snap["pages"]["b"]["blocked"] is False
