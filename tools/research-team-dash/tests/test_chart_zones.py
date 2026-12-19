"""Hand-stamped zones: shape from the base candle, tap counting, retirement, and the dashboard's one write path."""
import json
import os
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from team import chart_zones as Z
from team.config import Paths
from team.dash import Handler
from team.readers import Readers

T0 = 1797660000  # on a 15-minute boundary


def zone(kind="demand", lo=100.0, hi=110.0, tf=900):
    return {"kind": kind, "lo": lo, "hi": hi, "tf": tf, "t0": T0}


def path(points, start=T0 + 900, step=10):
    return [(start + i * step, p) for i, p in enumerate(points)]


class Shape(unittest.TestCase):
    C = {"open": 108.0, "high": 112.0, "low": 100.0, "close": 103.0}

    def test_wick_to_body(self):
        self.assertEqual(Z.shape(self.C, "demand", "wick_body", None), (100.0, 108.0, "wick_body"))
        self.assertEqual(Z.shape(self.C, "supply", "wick_body", None), (103.0, 112.0, "wick_body"))

    def test_full_and_body(self):
        self.assertEqual(Z.shape(self.C, "demand", "full", None)[:2], (100.0, 112.0))
        self.assertEqual(Z.shape(self.C, "demand", "body", None)[:2], (103.0, 108.0))

    def test_small_candle_uses_full_range(self):
        self.assertEqual(Z.shape(self.C, "demand", "auto", 40.0), (100.0, 112.0, "full"))   # 12 < half of 40
        self.assertEqual(Z.shape(self.C, "demand", "auto", 20.0)[2], "wick_body")
        self.assertEqual(Z.shape(self.C, "demand", "auto", None)[2], "wick_body")

    def test_single_price_is_refused(self):
        with self.assertRaises(Z.ZoneError):
            Z.shape({"open": 5, "high": 5, "low": 5, "close": 5}, "demand", "auto", None)


class Track(unittest.TestCase):
    def test_no_tap_until_price_has_left(self):
        s = Z.track(zone(), path([109, 108, 111, 109]))        # never got a zone-height away first
        self.assertEqual(len(s["taps"]), 0)

    def test_taps_and_third_tap_retires(self):
        pts = [125, 109, 111, 125, 108, 126, 110, 130, 105]
        s = Z.track(zone(), path(pts))
        self.assertEqual(len(s["taps"]), 3)
        self.assertEqual(s["status"], "exhausted")
        self.assertEqual(s["status_ts"], s["taps"][2])          # retired at the third tap; the later price is not read

    def test_wick_through_is_not_a_break_but_a_close_is(self):
        wick = path([125] + [95] * 3 + [104] * 40, step=10)     # dips under 100 inside a 5-minute candle, closes back in
        s = Z.track(zone(), wick)
        self.assertEqual(s["status"], "active")
        self.assertEqual(len(s["taps"]), 1)
        closed = path([125] + [95] * 70, step=10)               # a whole 5-minute candle ends below the far edge
        s2 = Z.track(zone(), closed)
        self.assertEqual(s2["status"], "broken")
        self.assertEqual(s2["status_ts"] % 300, 0)

    def test_supply_mirror(self):
        s = Z.track(zone("supply"), path([85, 101, 85, 100.5, 80, 104]))
        self.assertEqual((len(s["taps"]), s["status"]), (3, "exhausted"))

    def test_small_zone_expires_after_90_minutes_untouched(self):
        s = Z.track(zone(tf=300), [(T0 + 300 + i * 60, 130.0) for i in range(120)])
        self.assertEqual(s["status"], "expired")
        self.assertEqual(s["status_ts"], T0 + 300 + Z.DECAY_S)
        big = Z.track(zone(tf=900), [(T0 + 900 + i * 60, 130.0) for i in range(120)])
        self.assertEqual(big["status"], "active")               # a 15m zone has no time limit

    def test_adding_prices_later_gives_the_same_answer(self):
        pts = path([125, 109, 111, 125, 108, 126, 99, 101, 130, 105, 131])
        whole = Z.track(zone(), pts)
        part = Z.track(zone(), pts[:4])
        part = Z.track(zone(), pts[4:], part)
        self.assertEqual((whole["taps"], whole["status"]), (part["taps"], part["status"]))

    def test_nothing_before_the_base_candle_closes(self):
        s = Z.track(zone(), [(T0 + 10, 125.0), (T0 + 20, 105.0)])
        self.assertEqual(len(s["taps"]), 0)


def recorder(folder, rows):
    os.makedirs(os.path.join(folder, "research_data"))
    c = sqlite3.connect(os.path.join(folder, "research_data", "live_v2_202612.db"))
    c.execute("CREATE TABLE spot (ts_recv REAL, product TEXT, price REAL, bid REAL, ask REAL, ts_exch REAL, trade_id INTEGER, latency_ms REAL)")
    c.executemany("INSERT INTO spot VALUES (?, 'BTC-USD', ?, NULL, NULL, ?, ?, 1)", [(t + 0.5, p, t, i) for i, (t, p) in enumerate(rows)])
    c.commit(); c.close()


class Store(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        lab = os.path.join(self.tmp.name, "lab")
        rows = []
        for i in range(-900 * 6, 900):          # earlier candles swing 40 wide, the base candle runs 47100 -> 47060
            t = T0 + i
            p = 47000 + (i % 900) / 900 * 40 if i < 0 else 47100 - i / 900 * 40
            rows.append((t, round(p, 2)))
        rows += [(T0 + 900 + i, 47200.0) for i in range(0, 600)]          # leaves upward
        rows += [(T0 + 1500 + i, 47090.0) for i in range(0, 60)]          # comes back: first tap
        recorder(lab, rows)
        self.paths = Paths(lab=lab, bot_dir=self.tmp.name, data=os.path.join(self.tmp.name, "data"))
        self.z = Z.Zones(self.paths)
        self.now = T0 + 1600.0

    def tearDown(self):
        self.tmp.cleanup()

    def test_stamp_list_flip_delete(self):
        r = self.z.stamp(T0 + 400, 900, self.now)
        self.assertFalse(r["duplicate"])
        self.assertTrue(self.z.stamp(T0 + 5, 900, self.now)["duplicate"])   # same candle, same zone
        z = self.z.listing(self.now)[0]
        self.assertEqual((z["kind"], z["anchor"], z["t0"]), ("demand", "wick_body", T0))
        self.assertAlmostEqual(z["lo"], 47060.04, places=1)
        self.assertAlmostEqual(z["hi"], 47100.0, places=1)
        self.assertEqual((z["taps"], z["status"]), (1, "active"))
        self.assertEqual(self.z.listing(T0 + 1400.0)[0]["taps"], 0)          # asked about an earlier moment: no peeking ahead
        self.z.change(r["id"], "flip", self.now)
        self.assertEqual(self.z.listing(self.now)[0]["kind"], "supply")
        self.z.change(r["id"], "retire", self.now)
        self.assertEqual(self.z.listing(self.now)[0]["status"], "retired")
        self.z.change(r["id"], "delete", self.now)
        self.assertEqual(self.z.listing(self.now), [])

    def test_refusals(self):
        with self.assertRaises(Z.ZoneError):
            self.z.stamp(T0 + 400, 900, T0 + 500.0)            # the candle has not closed
        with self.assertRaises(Z.ZoneError):
            self.z.stamp(T0 - 900 * 50, 900, self.now)         # no recorded prices there
        with self.assertRaises(Z.ZoneError):
            self.z.stamp(T0, 10, self.now)                     # not a zone size

    def test_http_write_path_is_narrow(self):
        Handler.paths, Handler.readers, Handler.zones = self.paths, Readers(self.paths), self.z
        Handler.clock_offset = 0.0
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_port

        def call(method, url, body=None, headers=None):
            h = {"Content-Type": "application/json"}
            h.update(headers or {})
            req = urllib.request.Request(base + url, data=None if body is None else json.dumps(body).encode(), method=method, headers=h)
            try:
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read() or b"{}")
        try:
            import time as _t
            Handler.clock_offset = _t.time() - self.now
            self.assertEqual(call("POST", "/api/candles", {})[0], 405)
            self.assertEqual(call("POST", "/api/zones/x/y/z", {})[0], 405)
            self.assertEqual(call("DELETE", "/api/zones")[0], 405)
            self.assertEqual(call("POST", "/api/zones", {"t": T0, "tf": 900}, {"Origin": "https://example.com"})[0], 403)
            self.assertEqual(call("POST", "/api/zones", {"t": T0, "tf": 900}, {"Content-Type": "text/plain"})[0], 403)
            self.assertEqual(call("POST", "/api/zones", {"t": T0, "tf": 7})[0], 400)
            code, out = call("POST", "/api/zones", {"t": T0 + 3, "tf": 900}, {"Origin": base})
            self.assertEqual(code, 200)
            code, lst = call("GET", "/api/zones")
            self.assertEqual((code, len(lst["zones"]), lst["zones"][0]["id"]), (200, 1, out["id"]))
            self.assertEqual(call("POST", "/api/zones/%s/delete" % out["id"], {})[0], 200)
            self.assertEqual(sorted(os.listdir(self.paths.data)), ["zones.db"])     # the only file it wrote
        finally:
            srv.shutdown(); srv.server_close()


if __name__ == "__main__":
    unittest.main()
