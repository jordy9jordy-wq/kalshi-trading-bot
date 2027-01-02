"""Checks of the research code in research/lab: the replayed old bot, the scores, the money rule and the lock on unseen windows."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sqlite3
import subprocess
import sys
import types
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")
if importlib.util.find_spec("numba") is None:  # only speed: the same functions run as plain Python
    sys.modules["numba"] = types.SimpleNamespace(njit=lambda *a, **k: a[0] if a else lambda f: f)

from research.lab import data, holdout, incumbent, money, stats  # noqa: E402
from research.lab.paths import RESEARCH, SPLIT  # noqa: E402
from src.config import FeatureConfig  # noqa: E402
from src.data.models import MarketSnapshot, Orderbook, OrderbookLevel  # noqa: E402
from src.features.feature_engine import FeatureEngine  # noqa: E402
from src.model.predict import HeuristicModel  # noqa: E402
from src.strategy.edge_detector import EdgeDetector  # noqa: E402

UTC = timezone.utc


def test_replayed_old_bot_equals_the_bots_own_code() -> None:
    g = np.random.default_rng(1)
    engine = FeatureEngine(FeatureConfig())
    tick = "KXBTC15M-X"
    opinions = 0
    for _ in range(40):
        n = int(g.integers(200, 4000))
        step = g.choice([0.3, 3, 30])
        p = np.round(60_000 + np.cumsum(g.normal(0, step, n) + g.normal(0, 0.4) * step * 0.2), 2)
        v = np.round(g.exponential(0.01, n) + 1e-6, 6)
        i15, i1, hour = int(n * g.uniform(0.2, 0.7)), int(n - g.integers(1, 150)), int(g.integers(0, 24))
        model, prev = HeuristicModel(), float("nan")
        for cut in (n - 20, n - 7, n):
            price = [Decimal(str(x)) for x in p[:cut]]
            size = [Decimal(str(x)) for x in v[:cut]]
            mid, left, a1 = float(g.integers(5, 95)) / 100, float(g.uniform(0, 900)), min(i1, cut - 1)
            level = lambda x: [OrderbookLevel(price_dollars=Decimal(str(round(x, 2))), quantity=10)]  # noqa: E731
            now = datetime(2026, 9, 1, hour, tzinfo=UTC)
            snap = MarketSnapshot(
                timestamp=now, market_ticker=tick, spot_price=price[-1], spot_prices_1min=price[a1:],
                spot_prices_5min=price[i15:], spot_prices_30min=price, spot_volumes_1min=size[a1:],
                orderbook=Orderbook(ticker=tick, yes_levels=level(mid - 0.01), no_levels=level(1 - mid - 0.01),
                                    timestamp=now),
                implied_yes_prob=Decimal(str(mid)), time_to_expiry_seconds=left, volume=1000,
            )
            f = engine.compute(snap)
            real = model.predict(f, tick).probability_yes
            ex = np.zeros(12)
            ex[0] = (f.order_flow_imbalance * 0.4 + f.orderbook_top_concentration * 0.1
                     + f.orderbook_support_resistance * 0.5)
            t = incumbent.tick_features(p[:cut], v[:cut], 0, i15, a1, cut)
            s, c = incumbent.signals(t, f.time_to_expiry_normalized, hour, ex, incumbent.W)
            prev = incumbent.smooth(incumbent.raw_probability(s, c, incumbent.W), prev)
            mine = incumbent.anchor(prev, f.implied_probability)
            assert abs(round(mine, 4) - real) <= 1.01e-4
            opinions += real != 0.5
    assert opinions > 20  # the cases do reach the parts of the code that have an opinion


def test_a_flat_price_gives_the_same_band_position_as_the_bot() -> None:
    """20 trades at one price: rounding alone decides whether the band has a width, so the sums must run in the bot's order."""
    from src.features.indicators import bollinger_band_position

    g = np.random.default_rng(8)
    for _ in range(300):
        p = np.round(g.uniform(60_000, 120_000) + g.choice([0, 0, 0.01, 5]) * g.integers(0, 3, 40), 2)
        t = incumbent.tick_features(p, np.ones(40), 0, 0, 30, 40)
        assert t[7] == pytest.approx(bollinger_band_position(p, 20), abs=1e-9)


def test_a_tie_counts_as_yes_like_kalshis_rule() -> None:
    assert stats.side(np.array([0.5, 0.4999, 0.5001])).tolist() == [True, False, True]
    assert stats.correct(np.array([0.5, 0.5]), np.array([1, 0])).tolist() == [1, 0]


def test_compare_gives_the_agreed_measure() -> None:
    g = np.random.default_rng(3)
    y, t = (g.random(600) < 0.5).astype(float), np.arange(600) * 900.0 * 4
    a, b = np.clip(y * 0.2 + g.random(600) * 0.8, 0, 1), np.clip(y * 0.4 + g.random(600) * 0.6, 0, 1)
    r = stats.compare(a, b, y, t, draws=400)
    assert r["both_right"] + r["only_new"] + r["only_old"] + r["both_wrong"] == r["n"] == 600
    assert r["uplift"] == pytest.approx(100 * (r["acc_new"] - r["acc_old"]) / r["acc_old"])
    assert r["points"] == pytest.approx(100 * (r["only_new"] - r["only_old"]) / r["n"])
    assert r["uplift_range"][0] < r["uplift"] < r["uplift_range"][1]
    same = stats.compare(a, a, y, t, draws=50)
    assert same["uplift"] == 0 and same["uplift_range"] == [0, 0] and same["brier_diff"] == 0


def test_kindest_reading_never_hurts_the_old_bot() -> None:
    p, mid, y = np.array([0.5, 0.5, 0.7]), np.array([0.2, 0.9, 0.1]), np.array([0, 1, 1])
    r = holdout.tie_readings(p, mid, y)
    assert r["rule"].tolist() == [0, 1, 1]
    assert r["ties count half"].tolist() == [0.5, 0.5, 1]
    assert r["ties take Kalshi's side"].tolist() == [1, 1, 1]


def test_sign_test_is_exact() -> None:
    assert stats.sign_test(5, 0) == pytest.approx(2 / 32)
    assert stats.sign_test(0, 0) == 1


@pytest.mark.parametrize("price", [0.01, 0.27, 0.5, 0.83, 0.99])
def test_fee_is_the_bots_fee(price: float) -> None:
    mine = float(money.fee(np.array(price)))
    assert 0 <= float(EdgeDetector.compute_fee_dollars(1, price)) - mine <= 1.0001e-4


def test_money_rule_pays_the_price_a_seller_asked() -> None:
    bid, ask = np.array([0.40, 0.40, 0.40, 0.40]), np.array([0.42, 0.42, 0.42, 0.42])
    p, y = np.array([0.60, 0.20, 0.41, 0.60]), np.array([1, 0, 1, 0])
    r = money.trades(p, bid, ask, y)
    assert r["side"].tolist() == [1, -1, 0, 1]  # YES, NO, no buy, YES
    assert r["pay"][0] == pytest.approx(0.42)  # YES costs the YES ask
    assert r["pay"][1] == pytest.approx(0.60)  # NO costs one minus the YES bid
    assert r["net"][0] == pytest.approx(1 - 0.42 - 0.07 * 0.42 * 0.58)
    assert r["net"][2] == 0
    assert r["net"][3] == pytest.approx(-0.42 - 0.07 * 0.42 * 0.58)


def test_money_rule_stress_cases() -> None:
    one = lambda **k: money.trades(np.array([0.7]), np.array([0.58]), np.array([0.60]), np.array([1]), **k)  # noqa: E731
    assert one()["ok"][0]
    assert not one(cap=0.50)["ok"][0]
    assert not one(margin=0.10)["ok"][0]
    assert not one(bid2=np.array([np.nan]), ask2=np.array([np.nan]))["ok"][0]  # nobody was selling a minute later
    assert one(worse=0.01)["pay"][0] == pytest.approx(0.61)
    assert one(bid2=np.array([0.64]), ask2=np.array([0.66]))["pay"][0] == pytest.approx(0.66)


def test_worst_fall_follows_time_and_not_file_order() -> None:
    assert money.drawdown(np.array([-1.0, 2.0, -3.0]), np.array([2, 1, 3])) == pytest.approx(4)
    assert money.drawdown(np.array([1.0, 1.0]), np.array([1, 2])) == 0


def test_unseen_results_stay_shut_and_the_periods_do_not_overlap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "out").mkdir()
    (tmp_path / "raw").mkdir()
    close = np.array([SPLIT - 900, SPLIT, SPLIT + 900, SPLIT + 1800], float)
    tick = np.array(["A", "B", "C", "D"])
    np.savez(tmp_path / "out/feat_10.npz", X=np.zeros((4, 1), np.float32), names=np.array(["k_logit"]), tick=tick, T=close - 600, close=close)
    with sqlite3.connect(tmp_path / "raw/k.db") as q:
        q.execute("create table m (ticker, result)")
        q.executemany("insert into m values (?, 'yes')", [(t,) for t in tick])
    monkeypatch.setattr(data, "DATA", tmp_path)
    data.results.cache_clear()
    older, unseen = data.load(10), data.load(10, "unseen")
    data.results.cache_clear()
    assert older["tick"].tolist() == ["A", "B"] and older["y"].tolist() == [1, 1]
    assert unseen["tick"].tolist() == ["C", "D"] and "y" not in unseen
    assert older["close"].max() <= SPLIT < unseen["close"].min()


def test_the_unseen_windows_open_only_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    done = tmp_path / "holdout.json"
    done.write_text("{}")
    monkeypatch.setattr(holdout, "OUT", done)
    with pytest.raises(SystemExit, match="already opened"):
        holdout.guard()


def test_the_windows_do_not_open_on_half_a_replay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "out").mkdir()
    ticks = [f"W{i}" for i in range(100)]
    (tmp_path / "ho10.json").write_text(json.dumps([[t, 0] for t in ticks]))
    np.savez(tmp_path / "out/feat_10.npz", tick=np.array(ticks[:98]))
    np.savez(tmp_path / "out/old10.npz", tick=np.array(ticks[:60]))
    monkeypatch.setattr(holdout, "DATA", tmp_path)
    monkeypatch.setattr(holdout, "MARK", tmp_path / "opened.txt")
    monkeypatch.setattr(holdout, "guard", dict)
    assert holdout.replayed_share() == (60, 98)
    with pytest.raises(SystemExit, match="only 60 of 98"):
        holdout.main()
    assert not (tmp_path / "opened.txt").exists()


@pytest.mark.parametrize(("main", "kind", "says"), [
    ((9.5, 4, 15), (8.2, -0.3, 17), "missed in the kindest reading"),
    ((9.5, 4, 15), (8.4, 2, 15), "TARGET MET ON HOLDOUT. +9.5%"),
    ((7.0, 2.5, 11.9), (2.2, -1.4, 5.9), "not shown to be a gain"),
    ((1.0, -2, 4), (0.5, -3, 4), "Not shown to be better"),
    ((-5.0, -8, -2), (-6, -9, -3), "Fewer right calls"),
])
def test_the_headline_never_hides_how_fifty_percent_is_counted(main: tuple, kind: tuple, says: str) -> None:
    from research.lab import reports

    c = lambda v: dict(uplift=v[0], uplift_range=[v[1], v[2]])  # noqa: E731
    text = reports.headline(dict(primary=dict(result=c(main), tie_readings={reports.KIND: c(kind)})))
    assert says in text and "given Kalshi's side" in text or "kindest reading" in text and says in text


def test_frozen_files_are_the_ones_in_the_manifest() -> None:
    from research.lab.freeze import ROOT, sha

    man = json.loads((RESEARCH / "baseline_manifest.json").read_text())
    for name, want in {**man["code"], **man["challenger"]["files"]}.items():
        assert sha(ROOT / name) == want, name
    assert sha(RESEARCH / "evaluation_protocol.md") == man["protocol_sha256"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not here")
def test_the_page_counts_like_the_python_code(tmp_path: Path) -> None:
    """The page works its numbers out again for every filter. They must equal the Python ones."""
    g = np.random.default_rng(5)
    n = 900
    y = (g.random(n) < 0.5).astype(int)
    t = 1_788_000_000 + 900 * np.arange(n)
    make = lambda w: np.clip(np.round(y * w + g.random(n) * (1 - w), 4), 0.02, 0.98)  # noqa: E731
    old, new, mid = make(0.15), make(0.4), np.round(make(0.35), 2)
    old[:60] = 0.5
    bid, ask = np.round(mid - 0.01, 2), np.round(mid + 0.01, 2)
    units = lambda v: [int(round(x * 10_000)) for x in v]  # noqa: E731
    scope = dict(open=t.tolist(), y=y.tolist(), groups={}, marks={"10": dict(n=units(new), o=units(old), k=units(mid), b=units(bid), a=units(ask))})
    (tmp_path / "s.json").write_text(json.dumps(scope))
    shutil.copy(RESEARCH / "page/calc.js", tmp_path / "calc.mjs")
    (tmp_path / "run.mjs").write_text(
        "import {readFileSync} from 'fs'; import {cases, compare, money} from './calc.mjs';"
        "const r = cases(JSON.parse(readFileSync(new URL('./s.json', import.meta.url))), 10), c = compare(r, 'o'), m = money(r, 'n');"
        "delete c.rows; delete m.curve; console.log(JSON.stringify({c, m}));")
    js = json.loads(subprocess.run(["node", str(tmp_path / "run.mjs")], capture_output=True, text=True, check=True).stdout)
    c, m = js["c"], js["m"]
    a = stats.compare(old, new, y, t, draws=4000)
    b = money.summary(money.trades(new, bid, ask, y), t, 4000)
    assert [c["n"], c["both"], c["onlyNew"], c["onlyOld"], c["none"]] == [a[k] for k in ("n", "both_right", "only_new", "only_old", "both_wrong")]
    for k, v in (("up", "uplift"), ("points", "points"), ("brier0", "brier_old"), ("brier1", "brier_new"), ("log0", "logloss_old"), ("log1", "logloss_new"),
                 ("bal0", "balanced_old"), ("bal1", "balanced_new")):
        assert c[k] == pytest.approx(a[v], abs=1e-9), k
    assert c["upRange"] == pytest.approx(a["uplift_range"], abs=3)  # drawn at random on both sides
    assert m["trades"] == b["trades"]
    own = g.random(n) < 0.6
    scope["marks"]["10"]["op"] = own.astype(int).tolist()
    (tmp_path / "s.json").write_text(json.dumps(scope))
    (tmp_path / "run.mjs").write_text(
        "import {readFileSync} from 'fs'; import {cases, money} from './calc.mjs';"
        "const r = cases(JSON.parse(readFileSync(new URL('./s.json', import.meta.url))), 10);"
        "console.log(JSON.stringify([money(r, 'o').net, money(r, 'o', true).net]));")
    js2 = json.loads(subprocess.run(["node", str(tmp_path / "run.mjs")], capture_output=True, text=True, check=True).stdout)
    for v, p in zip(js2, (np.where(own, old, np.nan), old), strict=True):
        assert v == pytest.approx(money.trades(p, bid, ask, y)["net"].sum(), abs=1e-9)
    for k, v in (("won", "won"), ("paid", "paid"), ("needed", "needed"), ("cents", "cents_per_trade"), ("net", "total_dollars"), ("fall", "worst_fall_dollars")):
        assert m[k] == pytest.approx(b[v], abs=1e-9), k


def test_the_answer_is_the_average_of_the_last_minute_and_a_tie_is_yes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import csv
    import gzip

    from research.lab import audit

    assert audit.yes(100.0, 100.0) and audit.yes(100.01, 100.0) and not audit.yes(99.99, 100.0)
    monkeypatch.setattr(audit, "DATA", tmp_path)
    (tmp_path / "ex").mkdir()
    q = 1_788_000_300 // 900 * 900 + 900
    with gzip.open(tmp_path / "ex/rec_brti.csv.gz", "wt", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ts_index", "value"])
        w.writerows([s, 100.0 if s < q else 500.0] for s in range(q - 59, q))  # a flat minute
        w.writerow([q, 160.0])  # and a jump on the very last reading
    mean, n = audit.index_averages(0)[q]
    assert n == 60 and mean == pytest.approx(101.0)  # the last tick alone would have said 160
    assert not audit.yes(mean, 102.0)


def test_the_look_ahead_check_was_run_on_this_very_code() -> None:
    from research.lab.freeze import ROOT, sha

    r = json.loads((RESEARCH / "results_data/timing_check.json").read_text())
    assert r["windows_checked"] >= 500 and r["changed"] == 0 and r["later_changed"] == r["later_windows"] > 0
    assert sha(ROOT / "research/lab/features.py") == json.loads((RESEARCH / "baseline_manifest.json").read_text())["code"]["research/lab/features.py"]


def test_files_of_forecasts_are_the_ones_in_the_list() -> None:
    import hashlib

    text = (RESEARCH / "prediction_files.md").read_text()
    for name in ("baseline_window_predictions.csv.gz", "candidate_window_predictions.csv.gz", "paired_window_results.csv.gz", "results_data/paired_windows.csv.gz"):
        assert f"`{name}`" in text and hashlib.sha256((RESEARCH / name).read_bytes()).hexdigest() in text, name


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not here")
def test_the_page_never_makes_up_a_missing_number(tmp_path: Path) -> None:
    """No forecast, no quote worth a buy, too few days: the page must say nothing, not zero."""
    shutil.copy(RESEARCH / "page/calc.js", tmp_path / "calc.mjs")
    (tmp_path / "run.mjs").write_text("""
import {cases, compare, money, days, trade} from './calc.mjs';
const S = {open: [0, 900, 1800], y: [1, 0, 1], groups: {}, marks: {10: {n: [6000, null, 4000], o: [null, 5000, 5000], k: [5000, 5000, 5000], b: [4900, 4900, 9900], a: [5100, 5100, 10000]}}};
const r = cases(S, 10), q = {y: 1, a: .6, b: .58};
console.log(JSON.stringify({n: r.length, old: r.map(x => x.o), pair: compare(r, 'o').n, none: compare([], 'o'), few: days(r, x => [1, 1], s => s[0] / s[1]), nobuy: money([], 'n').trades,
  free: trade(.99, {y: 1, a: 1, b: .99}), cap: [trade(.9, q) && 1, trade(.9, q, .5)], loss: trade(.9, {y: 0, a: .6, b: .58}).net}));""")
    js = json.loads(subprocess.run(["node", str(tmp_path / "run.mjs")], capture_output=True, text=True, check=True).stdout)
    assert js["n"] == 2 and js["old"] == [None, 0.5] and js["pair"] == 1
    assert js["none"] is None and js["few"] is None and js["nobuy"] == 0 and js["free"] is None
    assert js["cap"] == [1, None]
    assert js["loss"] == pytest.approx(-0.6 - 0.07 * 0.6 * 0.4)


def test_the_fifty_cent_rule_leaves_out_dearer_buys() -> None:
    p, bid, ask, y = np.array([0.9, 0.7, 0.2]), np.array([0.58, 0.48, 0.55]), np.array([0.60, 0.50, 0.57]), np.array([1, 0, 0])
    r = money.trades(p, bid, ask, y, cap=0.50)
    assert r["ok"].tolist() == [False, True, True] and r["side"].tolist() == [0, 1, -1]


def test_new_windows_get_one_verdict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The verdict comes from the first 2,400 windows. What comes later can not turn a no into a yes."""
    from research.lab import shadow

    monkeypatch.setattr(shadow, "RESULTS", tmp_path)
    monkeypatch.setattr(shadow, "RESEARCH", tmp_path)
    g = np.random.default_rng(3)
    y = g.integers(0, 2, 6000)
    right_old = g.random(6000) < 0.67
    right_new = np.where(np.arange(6000) < 2400, right_old, True)  # equal at first, perfect afterwards
    p = lambda ok: np.where(ok == (y == 1), 0.8, 0.2)  # noqa: E731
    rows = [dict(minutes_left="10", decision_ts=str(1_800_000_300 + 900 * i), settled_yes=str(y[i]), p_yes_new=str(n), p_yes_old_bot=str(o), kalshi_mid="0.5", yes_bid="0.49", yes_ask="0.51")
            for i, (n, o) in enumerate(zip(p(right_new), p(right_old), strict=True))]
    r = shadow.report(rows, dict(frozen_at="2026-12-31T06:50:38+00:00"))
    assert r["against_old"]["uplift"] > 10
    assert r["verdict"]["uplift"] == 0 and r["status"] == "NOT CONFIRMED"
    assert shadow.report(rows[::-1], dict(frozen_at="2026-12-31T06:50:38+00:00"))["verdict"]["uplift"] == 0


def test_a_lead_is_judged_on_its_first_buys() -> None:
    from research.lab import money, shadow

    n = 3000
    tr = money.trades(np.full(n, 0.9), np.full(n, 0.49), np.full(n, 0.51), np.r_[np.zeros(1000), np.ones(2000)])
    first = money.summary(shadow.first_trades(tr, np.arange(n) * 900.0), np.arange(n) * 900.0)
    assert first["trades"] == 1000 and first["cents_per_trade"] < -50


def test_round_two_uses_older_windows_only() -> None:
    """Round two may not reach the results of the used-up months."""
    code = (RESEARCH / "lab/round2.py").read_text()
    assert "data.load(PRIMARY)" in code and "holdout.py" not in code and '"unseen"' not in code


def test_count_pays_the_later_price_of_the_look_it_bought_at() -> None:
    from research.lab import count_two

    look = lambda m, chance, bid, ask, bid2, ask2: {f"chance_{m}": chance, f"yes_bid_{m}": bid, f"yes_ask_{m}": ask, f"later_bid_{m}": bid2, f"later_ask_{m}": ask2}  # noqa: E731
    flat = look(10, 0.60, 0.59, 0.60, 0.61, 0.62)
    L = [
        dict(settled_yes=1, open_ts=0) | look(10, 0.75, 0.68, 0.69, 0.73, 0.74) | look(7, 0.75, 0.10, 0.11, 0.1, 0.2),
        dict(settled_yes=1, open_ts=900) | flat | look(7, 0.20, 0.28, 0.29, 0.25, 0.26),
        dict(settled_yes=1, open_ts=1800) | flat | look(7, 0.60, 0.59, 0.60, 0.5, 0.6),
    ]
    b = count_two.bets(L, 0.80, True)
    assert b["ok"].tolist() == [True, True, False]
    assert [round(float(x), 2) for x in b["pay"][:2]] == [0.69, 0.72]
    x = count_two.minute_later(L, b)
    assert x["ok"].tolist() == [True, True, False]
    assert [round(float(v), 2) for v in x["pay"][:2]] == [0.74, 0.75]  # YES at the later ask, NO at 1 less the later bid
    assert x["net"][0] > 0 > x["net"][1] and x["net"][2] == 0


def test_count_report_shows_the_later_price_at_the_first_look() -> None:
    from research.lab import count_two

    L = [dict(ticker=f"T{i}", settled_yes=int(i % 4 > 0), open_ts=i * 900, chance_10=0.75, yes_bid_10=0.68, yes_ask_10=0.69, later_bid_10=0.70, later_ask_10=0.71) for i in range(400)]
    text = count_two.report(L, 1798762223)
    assert "400 buys. On the first 300, first look: +4.5 cents" in text and "bought a minute later +2.6" in text


def test_the_flip_reading_counts_finished_minutes_only_once() -> None:
    from research.lab.r13_flip import read

    yes, no, level = (0.60, 0.61), (0.30, 0.32), (0.49, 0.51)
    r = read([yes, yes, no, level, no, yes])
    assert (r["flips"], r["started"], r["now"], r["ahead_for"]) == (2, 1, 1, 1)
    assert read([no, level, no])["flips"] == 0 and read([no, no])["ahead_for"] == -2
    assert read([yes, (None, 0.4), (0.20, 0.40), yes], 0.05)["flips"] == 0  # no price, or a gap over 5 cents: the minute does not count
    assert read([])["flips"] == 0


def test_the_count_shows_flips_beside_the_main_rule_without_a_result_too_early() -> None:
    from research.lab import count_two

    look = lambda m, chance, bid, ask, n: {f"chance_{m}": chance, f"yes_bid_{m}": bid, f"yes_ask_{m}": ask, f"later_bid_{m}": bid, f"later_ask_{m}": ask, f"changes_{m}": n}  # noqa: E731
    good, none = (0.75, 0.68, 0.69), (0.60, 0.59, 0.60)
    L = [dict(ticker=f"T{i}", settled_yes=i % 2, open_ts=1798762500 + 900 * i) | look(10, *(good if i % 3 else none), i % 4) | look(7, *good, 3) for i in range(1200)]
    say = lambda n: next(x for x in count_two.report(L[:n], 1798762223).splitlines() if "changed hands" in x)  # noqa: E731
    assert "none or one 33 buys, two 17 buys, three or more 50 buys. It decides" in say(100) and "cents" not in say(100)
    assert "cents" in say(1200)


def test_every_number_in_a_money_sentence_stands_in_that_tests_result() -> None:
    import csv
    import re

    from research.lab.labels import LOST, MONEY, NONE, OPEN, label

    rows = {r["experiment_id"]: r for r in csv.DictReader((RESEARCH / "experiment_registry.csv").open())}
    bare = lambda t: t.replace(",", "")  # noqa: E731
    for k, says in MONEY.items():
        said = bare(rows[k]["result"] + " " + rows[k]["what"] + " " + rows[k]["verdict"])
        for n in re.findall(r"\d+(?:\.\d+)?", bare(says)):
            assert re.search(rf"(?<![\d.]){re.escape(n)}(?!\d|\.\d)", said), (k, n)
    assert {label(r) for r in rows.values()} <= {LOST, OPEN, NONE, None}
    assert all(label(r) == LOST for r in rows.values() if r["verdict"].startswith("Lost"))
