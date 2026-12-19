"""Phase 1 checks. All data here is synthetic (tests/fixtures.py).   python3 -m unittest discover -s tests -v"""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import re
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from team import snapshot as S
from team import readers as R
from team.config import Paths
from team.readers import Readers, ReadOnlyViolation, http_get_json, ro
from team.service import Service
from team.store import Store
from tests import fixtures as F

HERE = os.path.dirname(os.path.abspath(__file__))


def run(svc: Service, start: float, end: float, step: float = 1.0) -> None:
    t = start
    while t <= end:
        svc.tick(t)
        t += step


def kinds(store: Store) -> dict:
    out: dict = {}
    for e in store.events_after(0, 10**7):
        out.setdefault(e["kind"], []).append(e)
    return out


def tree_hash(root: str) -> dict:
    out = {}
    for d, _, files in os.walk(root):
        for f in files:
            p = os.path.join(d, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = hashlib.sha256(fh.read()).hexdigest()
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def service(self, paths: Paths, db: str | None = None) -> Service:
        return Service(paths, Store(db or ":memory:"), live=False)


class WindowLifecycle(Base):
    def test_one_open_fifteen_minutes_one_close_per_window(self):
        p = F.build(self.root, windows=3, first_seen_delay=0.0)
        svc = self.service(p)
        run(svc, F.T0, F.T0 + 3 * 900 + 120)
        k = kinds(svc.store)
        for i in range(3):
            tk = F.ticker_for(F.T0 + (i + 1) * 900)
            self.assertEqual(sum(e["window"] == tk for e in k["window_open"]), 1)
            self.assertEqual(sorted(e["data"]["minute"] for e in k["minute"] if e["window"] == tk), list(range(15)))
            self.assertEqual(sum(e["window"] == tk for e in k["window_close"]), 1)
            self.assertEqual(sum(e["window"] == tk for e in k["window_settled"]), 1)
        self.assertEqual(k["window_settled"][0]["data"]["result"], "yes")
        self.assertTrue(k["window_settled"][0]["data"]["sources_agree"])

    def test_close_event_carries_kalshi_close_time_not_detection_time(self):
        p = F.build(self.root, windows=1)
        svc = self.service(p)
        run(svc, F.T0, F.T0 + 960, step=7.0)  # a coarse clock: detection is late, the event time is not
        e = kinds(svc.store)["window_close"][0]
        self.assertEqual(e["ts"], F.T0 + 900)
        self.assertGreaterEqual(e["detected_ts"], e["ts"])

    def test_start_mid_window_does_not_backfill(self):
        p = F.build(self.root, windows=1)
        svc = self.service(p)
        run(svc, F.T0 + 400, F.T0 + 960)
        k = kinds(svc.store)
        self.assertEqual(k["window_open"][0]["data"]["from_minute"], 6)
        self.assertEqual(sorted(e["data"]["minute"] for e in k["minute"]), list(range(6, 15)))

    def test_unsettled_window_waits_then_says_so(self):
        p = F.build(self.root, windows=1, settle=False)
        svc = self.service(p)
        run(svc, F.T0, F.T0 + 900 + 2 * 3600 + 60, step=20.0)
        k = kinds(svc.store)
        self.assertNotIn("window_settled", k)
        self.assertEqual(len(k["window_unsettled"]), 1)

    def test_lab_decision_event_once(self):
        p = F.build(self.root, windows=1)
        svc = self.service(p)
        run(svc, F.T0, F.T0 + 900)
        d = kinds(svc.store)["lab_decision"]
        self.assertEqual(len(d), 1)
        self.assertEqual((d[0]["data"]["minute"], d[0]["data"]["action"], d[0]["data"]["side"]), (5, "watch", "UP"))


class RestartAndDuplicates(Base):
    def test_restart_mid_window_creates_no_duplicate(self):
        p = F.build(self.root, windows=2)
        db = os.path.join(self.root, "team.db")
        a = self.service(p, db)
        run(a, F.T0, F.T0 + 500)
        a.store.close()
        b = self.service(p, db)  # a new process: state comes back from the store
        run(b, F.T0 + 470, F.T0 + 2 * 900 + 120)  # overlaps the first run by 30 s
        k = kinds(b.store)
        ids = [e["id"] for v in k.values() for e in v]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(k["window_open"]), 2)
        self.assertEqual(len(k["window_close"]), 2)
        self.assertEqual(len(k["minute"]), 30)

    def test_replaying_the_same_span_adds_nothing(self):
        p = F.build(self.root, windows=1)
        db = os.path.join(self.root, "team.db")
        a = self.service(p, db)
        run(a, F.T0, F.T0 + 1000)
        n = a.store.count()
        a.store.close()
        b = Service(p, Store(db), live=False)
        b.detector.pending.clear()  # worst case: a process that remembers nothing
        b.detector.stale.clear()
        run(b, F.T0, F.T0 + 1000)
        self.assertEqual(b.store.count(), n)
        self.assertGreater(b.stats["events_dup"], 0)

    def test_window_that_closed_while_down_is_closed_on_restart(self):
        p = F.build(self.root, windows=2)
        db = os.path.join(self.root, "team.db")
        a = self.service(p, db)
        run(a, F.T0, F.T0 + 300)
        a.store.close()
        b = self.service(p, db)
        run(b, F.T0 + 1200, F.T0 + 1260)  # back 5 minutes after the first window closed
        closes = [e for e in kinds(b.store)["window_close"] if e["window"] == F.ticker_for(F.T0 + 900)]
        self.assertEqual(len(closes), 1)
        self.assertEqual(closes[0]["ts"], F.T0 + 900)
        self.assertGreater(closes[0]["data"]["late_s"], 290)
        self.assertEqual(closes[0]["data"]["minutes_seen"], 6)  # minutes 0 to 5 only; the rest are not invented

    def test_events_and_snapshots_are_append_only(self):
        p = F.build(self.root, windows=1)
        svc = self.service(p)
        run(svc, F.T0, F.T0 + 120)
        for sql in ("UPDATE events SET kind = 'x'", "DELETE FROM events", "UPDATE snapshots SET body = '{}'", "DELETE FROM snapshots"):
            with self.assertRaises(sqlite3.DatabaseError):
                svc.store.c.execute(sql)

    def test_broken_subscriber_does_not_stop_monitoring(self):
        p = F.build(self.root, windows=1)
        svc = self.service(p)
        svc.subscribers.append(lambda e: 1 / 0)
        run(svc, F.T0, F.T0 + 200)
        self.assertGreaterEqual(len(kinds(svc.store)["minute"]), 3)
        self.assertGreater(svc.stats["errors"], 0)


class Freshness(Base):
    def test_stale_value_is_sent_as_missing_never_as_the_old_number(self):
        p = F.build(self.root, windows=1, spot_gap=(F.T0 + 300, F.T0 + 420))
        snap = S.build(Readers(p), F.T0 + 343.0, live=False)
        f = snap["fields"]["spot"]
        self.assertFalse(f["fresh"])
        self.assertIsNone(f["value"])
        self.assertTrue(f["reason"].startswith("stale"))
        self.assertNotIn("bid", f)
        self.assertNotIn("ask", f)
        self.assertNotIn("50", json.dumps({k: v for k, v in f.items() if k not in ("last_recv_ts", "age_s", "limit_s", "reason")}))
        self.assertIn("spot", snap["missing"])
        self.assertFalse(snap["assessable"])

    def test_feed_stale_and_recovered_once_each(self):
        p = F.build(self.root, windows=1, spot_gap=(F.T0 + 300, F.T0 + 420))
        svc = self.service(p)
        run(svc, F.T0 + 1, F.T0 + 600)
        k = kinds(svc.store)
        st = [e for e in k["feed_stale"] if e["data"]["feed"] == "spot"]
        rc = [e for e in k["feed_recovered"] if e["data"]["feed"] == "spot"]
        self.assertEqual((len(st), len(rc)), (1, 1))
        self.assertAlmostEqual(st[0]["data"]["since"], F.T0 + 299.1, places=1)
        self.assertAlmostEqual(rc[0]["data"]["down_s"], 121, delta=3)
        bad = [e for e in k["minute"] if not e["data"]["assessable"]]
        self.assertEqual(sorted(e["data"]["minute"] for e in bad), [0, 6, 7])  # minute 0 (no book yet at first sight) and the two that began with spot stale

    def test_missing_lab_minute_is_reported(self):
        p = F.build(self.root, windows=1, lab_skip={(0, 7), (0, 8)})
        svc = self.service(p)
        run(svc, F.T0, F.T0 + 900)
        st = [e for e in kinds(svc.store)["feed_stale"] if e["data"]["feed"] == "lab"]
        self.assertEqual(len(st), 1)

    def test_new_window_start_is_not_a_fault(self):
        p = F.build(self.root, windows=2)
        svc = self.service(p)
        run(svc, F.T0 + 1, F.T0 + 1800)
        self.assertNotIn("feed_stale", kinds(svc.store))

    def test_no_window_for_a_minute_is_a_fault(self):
        p = F.build(self.root, windows=1)
        svc = self.service(p)
        run(svc, F.T0 + 800, F.T0 + 1100)  # nothing listed after the only window
        st = [e for e in kinds(svc.store)["feed_stale"] if e["data"]["feed"] == "market"]
        self.assertEqual(len(st), 1)


class SnapshotContract(Base):
    def test_shape_and_provenance(self):
        p = F.build(self.root, windows=1)
        snap = S.build(Readers(p), F.T0 + 200.0, live=False)
        self.assertEqual(snap["schema_version"], 1)
        for k in ("snapshot_id", "ts", "mode", "window", "fields", "missing", "assessable"):
            self.assertIn(k, snap)
        w = snap["window"]
        self.assertEqual((w["minute"], w["length_s"], w["ticker"]), (3, 900.0, F.ticker_for(F.T0 + 900)))
        for name in ("spot", "brti", "book", "lab", "bot_prediction"):
            f = snap["fields"][name]
            self.assertTrue(f["fresh"], name)
            for k in ("source", "event_ts", "recv_ts", "age_s", "limit_s"):
                self.assertIn(k, f, name + "." + k)
            self.assertLessEqual(f["recv_ts"], snap["ts"])
        b = snap["fields"]["book"]
        self.assertEqual((b["no_ask"], b["no_bid"], b["mid"]), (0.5, 0.48, 0.51))
        self.assertTrue(snap["assessable"])

    def test_same_inputs_same_id(self):
        p = F.build(self.root, windows=1)
        a = S.build(Readers(p), F.T0 + 200.0, live=False)
        b = S.build(Readers(p), F.T0 + 200.0, live=False)
        c = S.build(Readers(p), F.T0 + 201.0, live=False)
        self.assertEqual(a["snapshot_id"], b["snapshot_id"])
        self.assertNotEqual(a["snapshot_id"], c["snapshot_id"])

    def test_no_lookahead(self):
        p = F.build(self.root, windows=2)
        r = Readers(p)
        for t in (F.T0 + 50.0, F.T0 + 451.3, F.T0 + 899.9, F.T0 + 905.0, F.T0 + 1300.0):
            snap = S.build(r, t, live=False)
            for name, f in snap["fields"].items():
                if f["fresh"]:
                    self.assertLessEqual(f["recv_ts"], t, name)
            if snap["window"]:
                self.assertGreater(snap["window"]["close_ts"], t)
                self.assertLessEqual(snap["window"]["first_seen"], t)

    def test_minute_matches_the_lab_rule(self):
        c = F.T0 + 900
        self.assertEqual([S.minute_of(c - s, c) for s in (900, 841, 840, 60.5, 60, 0.1, -5)], [0, 0, 1, 13, 14, 14, 14])


class ClockChange(Base):
    """Window times come from Kalshi's own UTC open and close times, so a US clock change cannot move a boundary."""

    def _span(self, y, mo, d):
        ny = ZoneInfo("America/New_York")
        return datetime(y, mo, d, 0, 0, tzinfo=ny).timestamp()

    def _check(self, start):
        p = F.build(self.root, start=start, windows=16, bot=False)  # 00:00 to 04:00 or 05:00 local, across the change
        svc = self.service(p)
        run(svc, start, start + 16 * 900 + 120, step=5.0)
        k = kinds(svc.store)
        self.assertEqual(len(k["window_open"]), 16)
        self.assertEqual(len(k["window_close"]), 16)
        self.assertEqual(len(k["minute"]), 16 * 15)
        closes = sorted(e["ts"] for e in k["window_close"])
        self.assertEqual({round(b - a) for a, b in zip(closes, closes[1:])}, {900})

    def test_autumn_repeated_hour(self):
        self._check(self._span(2026, 11, 1))

    def test_spring_skipped_hour(self):
        self._check(self._span(2027, 3, 14))


class ReadOnly(Base):
    def test_database_handles_refuse_writes(self):
        p = F.build(self.root, windows=1)
        for path in (p.recorder_db(), p.window_log, p.tracker, p.bot_db):
            c = ro(path)
            for sql in ("CREATE TABLE x (a)", "DELETE FROM sqlite_master", "INSERT INTO sqlite_master VALUES (1,2,3,4,5)"):
                with self.assertRaises(sqlite3.DatabaseError):
                    c.execute(sql)
            c.close()

    def test_other_programs_files_are_byte_identical_after_a_run(self):
        p = F.build(self.root, windows=2)
        before = (tree_hash(p.lab), tree_hash(p.bot_dir))
        svc = self.service(p, os.path.join(self.root, "team-data", "team.db"))
        run(svc, F.T0, F.T0 + 1900)
        svc.store.close()
        self.assertEqual(before, (tree_hash(p.lab), tree_hash(p.bot_dir)))

    def test_only_get_api_state_on_the_local_machine_is_possible(self):
        for url in ("http://127.0.0.1:8080/api/toggle-trading", "http://127.0.0.1:8080/api/switch-mode",
                    "http://127.0.0.1:8080/api/state?x=1", "https://127.0.0.1:8080/api/state",
                    "http://api.elections.kalshi.com/api/state", "http://example.com/api/state", "file:///etc/passwd"):
            with self.assertRaises(ReadOnlyViolation):
                http_get_json(url)

    def test_bot_is_read_with_one_get_and_nothing_else(self):
        seen = []

        class H(http.server.BaseHTTPRequestHandler):
            def _any(self):
                seen.append((self.command, self.path))
                body = json.dumps({"mode": "paper", "cycle": 7, "trading_paused": False, "secret_thing": "x"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            do_GET = do_POST = do_PUT = do_DELETE = _any

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            p = F.build(self.root, windows=1)
            p.bot_url = "http://127.0.0.1:%d" % srv.server_address[1]
            svc = Service(p, Store(":memory:"), live=True)
            st = svc.readers.bot_state(F.T0, True)
            self.assertEqual(st["value"], "paper")
            self.assertNotIn("secret_thing", json.dumps(st))
            for i in range(25):
                svc.tick(F.T0 + i)  # the live path, 25 seconds of it
        finally:
            srv.shutdown()
        self.assertTrue(seen)
        self.assertEqual({s for s in seen}, {("GET", "/api/state")})
        self.assertLessEqual(len(seen), 4)  # one direct read plus one every 10 s

    def test_source_has_no_write_statement_and_no_other_network_code(self):
        root = os.path.join(os.path.dirname(HERE), "team")
        src = {}
        for f in os.listdir(root):
            if f.endswith(".py"):
                with open(os.path.join(root, f), encoding="utf-8") as fh:
                    src[f] = fh.read()
        # Only store.py may contain SQL that writes, and it only ever opens the team's own database.
        # The desk (desk.py with its ledger in llm.py) writes its own desk.db and opens the team database read-only.
        self.assertEqual(src["desk.py"].count("sqlite3.connect("), 2)
        self.assertIn('"desk.db"', src["desk.py"])
        self.assertIn('self.paths.team_db) + "?mode=ro"', src["desk.py"])
        self.assertNotIn("sqlite3.connect(", src["llm.py"])
        # The chart's zones (chart_zones.py) write only their own zones.db; recorder prices come through the
        # read-only `many` reader.
        if "chart_zones.py" in src:
            self.assertEqual(src["chart_zones.py"].count("sqlite3.connect("), 1)
            self.assertIn('os.path.join(paths.data, "zones.db")', src["chart_zones.py"])
            self.assertIn("sqlite3.connect(self.path", src["chart_zones.py"])
        for f, text in src.items():
            if f in ("store.py", "desk.py", "llm.py", "chart_zones.py", "ledger.py"):  # ledger.py: see tests/test_ledger.py
                continue
            self.assertIsNone(re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|ATTACH|VACUUM)\b\s", text), f)
        for f, text in src.items():
            if f == "discord_feed.py":  # the one file allowed to reach the internet, and only Discord
                self.assertEqual(set(re.findall(r"https://([a-z0-9.-]+)", text)) - {"github.com"}, {"discord.com"})
                continue
            if f == "chart_data.py":  # the chart's volume source: one public GET endpoint at Coinbase, no key, nothing sent
                self.assertEqual(set(re.findall(r"https://", text)), {"https://"})
                self.assertEqual(text.count('"https://"'), 1)
                self.assertIn('HOST = "api.exchange.coinbase.com"', text)
                self.assertEqual(len(re.findall(r"urllib\.request\.Request\(", text)), 1)
                self.assertIn('method="GET"', text)
                self.assertNotIn("data=", text)
                self.assertNotIn("sqlite3", text)
            elif f != "readers.py":
                self.assertNotIn("urllib.request", text, f)
            for bad in ("import requests", "import socket", "http.client", "subprocess", "os.system", "websockets", "aiohttp"):
                self.assertNotIn(bad, text, f + ": " + bad)
        self.assertEqual(len(re.findall(r"urllib\.request\.Request\(", src["readers.py"])), 1)
        self.assertIn('method="GET"', src["readers.py"])
        for f, text in src.items():
            for pat in (r"create_order", r"place_order", r"cancel_order", r"/orders\b", r"portfolio", r"kalshi_key",
                        r"KALSHI_KEY", r"\.env\b", r"private_key", r"\.pem\b", r"toggle-", r"switch-mode"):
                self.assertIsNone(re.search(pat, text), f + ": " + pat)

    def test_store_never_opens_another_programs_database(self):
        p = F.build(self.root, windows=1)
        self.assertTrue(os.path.realpath(p.team_db).startswith(os.path.realpath(p.data)))
        for other in (p.lab, p.bot_dir):
            self.assertFalse(os.path.realpath(p.team_db).startswith(os.path.realpath(other)))


if __name__ == "__main__":
    unittest.main()
