"""Stage 5 of the chart work: BTC volume, outage fill, Kalshi liquidity, prior highs and lows."""
import os
import sqlite3
import tempfile
import unittest

from team import chart_data as D
from team.dash import build_candles
from tests.test_candles import ticks

T0 = 1797660000  # on a 15-minute edge


def cb(minutes):
    """A stand-in for Coinbase: {minute: (low, high, open, close, vol)}; records each call."""
    calls = []

    def fetch(start, end):
        calls.append((start, end))
        return [[t] + list(v) for t, v in sorted(minutes.items(), reverse=True) if start <= t <= end]
    fetch.calls = calls
    return fetch


class Loader(unittest.TestCase):
    def test_asks_once_in_chunks_and_keeps_closed_minutes_only(self):
        data = {T0 + 60 * i: (100, 110, 101, 109, 2.0) for i in range(700)}
        f = cb(data)
        m = D.Minutes(f)
        now = T0 + 700 * 60 + 30
        m.load(T0, now)
        self.assertIsNone(m.error)
        self.assertEqual(len(f.calls), 3)
        self.assertTrue(all((e - s) // 60 < D.CHUNK for s, e in f.calls))
        self.assertEqual(len(m.m), 700)
        m.load(T0, now)
        self.assertEqual(len(f.calls), 3)                       # nothing new to ask
        self.assertIsNone(m.get(T0 + 700 * 60, now))            # the minute still forming is never used
        self.assertIsNone(m.get(T0 + 60, T0 + 90))              # nor a minute that had not closed at that moment

    def test_a_just_closed_minute_missing_from_the_answer_is_asked_again(self):
        data = {T0: (1, 2, 1, 2, 1.0)}
        f = cb(data)
        m = D.Minutes(f)
        m.load(T0, T0 + 125)                                    # minute T0+60 closed 5 s ago and is not published yet
        self.assertNotIn(T0 + 60, m.asked)
        data[T0 + 60] = (1, 2, 1, 2, 3.0)
        D.TAIL_S, keep = 0.0, D.TAIL_S
        try:
            m.load(T0, T0 + 130)
        finally:
            D.TAIL_S = keep
        self.assertEqual(m.m[T0 + 60]["vol"], 3.0)

    def test_failure_is_reported_and_never_raises(self):
        def boom(s, e):
            raise OSError("no network")
        m = D.Minutes(boom)
        m.load(T0, T0 + 600)
        self.assertIn("OSError", m.error)
        self.assertEqual(m.m, {})


class Fill(unittest.TestCase):
    def setUp(self):
        self.rows = ticks(T0, 1800, skip=((300, 660),))        # recorder off from minute 5 to minute 11
        self.now = T0 + 1800
        data = {T0 + 60 * i: (46000 + i, 47900 + i, 46950.0 + i, 46960.0 + i, 1.5) for i in range(30)}
        data[T0 + 8 * 60] = (47000, 47000, 47000, 47000, 0.0)   # an exchange halt: flat price, no volume
        self.m = D.Minutes(cb(data))
        self.m.load(T0, self.now)

    def test_only_missing_minutes_are_filled_and_marked(self):
        c1 = build_candles(self.rows, 60)
        out = D.fill(c1, c1, 60, T0, self.now, self.m)
        by = {c["time"]: c for c in out}
        for c in c1:
            self.assertIs(by[c["time"]], c)                     # recorder minutes are returned untouched
        for i in (5, 6, 7, 9, 10):
            self.assertEqual(by[T0 + 60 * i]["fill"], 1)
            self.assertIsNone(by[T0 + 60 * i]["trades"])
            self.assertEqual(by[T0 + 60 * i]["high"], 47900 + i)
        self.assertNotIn(T0 + 8 * 60, by)                       # the halted minute stays empty

    def test_larger_candle_is_its_minutes_put_together(self):
        c1 = build_candles(self.rows, 60)
        f1 = D.fill(c1, c1, 60, T0, self.now, self.m)
        for tf in (300, 900):
            big = D.fill(build_candles(self.rows, tf), c1, tf, T0, self.now, self.m)
            for b in big:
                parts = [c for c in f1 if b["time"] <= c["time"] < b["time"] + tf]
                self.assertEqual(b["open"], parts[0]["open"])
                self.assertEqual(b["close"], parts[-1]["close"])
                self.assertEqual(b["high"], max(p["high"] for p in parts))
                self.assertEqual(b["low"], min(p["low"] for p in parts))
                self.assertEqual(b.get("fill", 0), sum(p.get("fill", 0) for p in parts))

    def test_no_lookahead(self):
        c1 = [c for c in build_candles(self.rows, 60) if c["time"] < T0 + 300]
        out = D.fill(c1, c1, 60, T0, T0 + 6 * 60 + 30, self.m)    # as of half way through minute 6
        self.assertEqual([c["time"] for c in out if c.get("fill")], [T0 + 300])

    def test_volume(self):
        c1 = build_candles(self.rows, 60)
        c5 = D.fill(build_candles(self.rows, 300), c1, 300, T0, self.now - 30, self.m)
        D.add_volume(c5, 300, self.now - 30, self.m)
        by = {c["time"]: c for c in c5}
        self.assertEqual(by[T0]["vol"], 7.5)
        self.assertEqual(by[T0 + 300]["vol"], 6.0)             # one of its minutes was the halt, with zero volume
        self.assertIsNone(by[T0 + 1500]["vol"])                # still forming
        self.m.asked.discard(T0 + 60)
        del self.m.m[T0 + 60]
        D.add_volume(c5, 300, self.now, self.m)
        self.assertIsNone(by[T0]["vol"])                       # a minute never fetched: unknown, not zero


class Liquidity(unittest.TestCase):
    def test_per_candle_averages_and_traded(self):
        d = tempfile.mkdtemp()
        db = os.path.join(d, "live_v2_202612.db")
        c = sqlite3.connect(db)
        c.executescript("CREATE TABLE book (ts_recv REAL, ticker TEXT, yes_bid REAL, yes_ask REAL, depth_yes_3c REAL, depth_no_3c REAL);"
                        "CREATE TABLE trades_sec (win INTEGER, sec INTEGER, c_yes REAL, c_no REAL);")
        for i in range(120):
            c.execute("INSERT INTO book VALUES (?,?,?,?,?,?)", (T0 + i + 0.5, "KXBTC15M-X", 0.40, 0.42 if i < 60 else 0.44, 1000 + i, 500))
            c.execute("INSERT INTO trades_sec VALUES (?,?,?,?)", (T0 + 900, T0 + i, 10, 5))
        c.execute("INSERT INTO book VALUES (?,?,?,?,?,?)", (T0 + 10, "KXETH15M-X", 0.1, 0.9, 1, 1))
        c.commit(); c.close()
        rows = D.liquidity(db, 60, T0, T0 + 89.9)                 # as of second 90: nothing later is counted
        self.assertEqual([r["time"] for r in rows], [T0, T0 + 60])
        self.assertEqual(rows[0]["spread"], 0.02)
        self.assertEqual(rows[1]["spread"], 0.04)
        self.assertEqual(rows[0]["yes_3c"], round(1000 + 29.5))
        self.assertEqual((rows[0]["traded_yes"], rows[0]["traded_no"]), (600, 300))
        self.assertEqual(rows[1]["n"], 30)
        self.assertEqual(rows[1]["traded_yes"], 300)
        self.assertEqual(D.liquidity(None, 60, T0, T0 + 90), [])


def bar(i, hi, lo, tf=300):
    return {"time": T0 + i * tf, "open": lo, "high": hi, "low": lo, "close": hi}


class Levels(unittest.TestCase):
    def test_pivot_needs_two_closed_candles_each_side(self):
        cs = [bar(i, h, h - 50) for i, h in enumerate([100, 110, 150, 120, 115, 118, 117])]
        now = T0 + 7 * 300
        self.assertEqual([(p["side"], p["price"]) for p in D.pivots(cs, 300, now) if p["side"] == "high"], [("high", 150)])
        self.assertEqual(D.pivots(cs, 300, T0 + 4 * 300 + 10), [])  # the second candle after it has not closed yet
        holed = cs[:3] + cs[4:]
        self.assertEqual([p for p in D.pivots(holed, 300, now) if p["price"] == 150], [])  # a hole beside it: not judged

    def test_unswept_levels_nearest_first_and_equal_highs_joined(self):
        hs = [100, 110, 150, 120, 115, 149.99, 117, 112, 130, 111, 108, 105, 104]
        cs = [bar(i, h, h - 50) for i, h in enumerate(hs)]
        now = T0 + len(hs) * 300
        out = D.levels({300: cs}, cs, now)
        highs = [x for x in out if x["side"] == "high"]
        self.assertEqual([x["price"] for x in highs], [130, 150])   # nearest first; 149.99 and 150 are one level at 150
        self.assertEqual(highs[1]["count"], 2)
        self.assertEqual(highs[0]["away"], 26)
        cs.append(bar(len(hs), 135, 100))                          # price trades through 130
        out = D.levels({300: cs[:-1]}, cs, now + 300)
        self.assertEqual([x["price"] for x in out if x["side"] == "high"], [150])


class LateFlips(unittest.TestCase):
    def book(self, close, mids):
        """One row a second for the last five minutes; mids[m] is the mid during minute m before the close."""
        return [{"ts": close - left + 0.5, "yes_bid": mids[(left - 1) // 60 + 1] - 0.005, "yes_ask": mids[(left - 1) // 60 + 1] + 0.005}
                for left in range(300, 0, -1) if (left - 1) // 60 + 1 in mids]

    def test_flip_needs_95_on_the_losing_side_at_a_minute_end(self):
        c = T0 + 900
        up = self.book(c, {5: 0.60, 4: 0.90, 3: 0.97, 2: 0.80, 1: 0.10})
        f = D.flip_of(up, c, "no")
        self.assertEqual((f["flip"], f["peak_wrong"], f["minutes_left"]), (True, 0.97, 3))
        self.assertFalse(D.flip_of(up, c, "yes")["flip"])              # it was never 95% against YES
        self.assertFalse(D.flip_of(self.book(c, {5: .6, 4: .9, 3: .94, 2: .8, 1: .1}), c, "no")["flip"])
        down = self.book(c, {5: 0.5, 4: 0.2, 3: 0.04, 2: 0.03, 1: 0.6})
        f = D.flip_of(down, c, "yes")
        self.assertEqual((f["flip"], f["peak_wrong"], f["minutes_left"]), (True, 0.97, 2))

    def test_unrecorded_window_is_not_called_no_flip(self):
        c = T0 + 900
        f = D.flip_of(self.book(c, {5: 0.99, 4: 0.99}), c, "no")
        self.assertEqual((f["seen"], f["flip"]), (False, False))
        self.assertFalse(D.flip_of([], c, "yes")["seen"])

    def test_recent_counts_only_closed_settled_windows(self):
        d = tempfile.mkdtemp()
        db = os.path.join(d, "live_v2_202612.db")
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE book (ts_recv REAL, ticker TEXT, yes_bid REAL, yes_ask REAL)")
        wins = []
        for i, (res, mid) in enumerate((("no", 0.97), ("yes", 0.97), (None, 0.97), ("no", 0.97))):
            close = T0 + 900 * (i + 1)
            wins.append({"ticker": "W%d" % i, "open_ts": close - 900, "close_ts": close, "result": res})
            for r in self.book(close, {m: mid for m in range(1, 6)}):
                con.execute("INSERT INTO book VALUES (?,?,?,?)", (r["ts"], "W%d" % i, r["yes_bid"], r["yes_ask"]))
        con.commit(); con.close()
        fl = D.Flips()
        r = fl.recent(db, wins, T0 + 900 * 3 + 10)                     # the fourth window has not closed yet
        self.assertEqual([f["ticker"] for f in r["flips"]], ["W0"])
        self.assertEqual((r["last_flip_ts"], r["in_span"], r["windows_seen"], r["windows_expected"]), (T0 + 900, 1, 2, 56))
        self.assertNotIn("W2", fl.done)                                # no result yet: asked again next time
        r = fl.recent(db, wins, T0 + 900 * 4 + 10)
        self.assertEqual([f["ticker"] for f in r["flips"]], ["W0", "W3"])
        self.assertEqual(fl.recent(db, wins, T0 + 900 * 4 + 10 + 15 * 3600)["in_span"], 0)   # both older than 14 hours


class RuleZones(unittest.TestCase):
    """The chart shows the zones the ledger's detector (team/zones.py) draws; it adds no rule of its own."""

    def ticks(self):
        rows, p = [], 47000.0
        for s in range(0, 6 * 3600, 5):                       # quiet market: a small zigzag, then one sharp move up
            m = s // 300
            if m == 60:
                p = 47000.0 - (s % 300) / 30.0                # a down 5m candle, the base
            elif m in (61, 62):
                p += 0.9                                      # then price leaves upward fast
            else:
                p += 0.02 if (s // 150) % 2 == 0 else -0.02
            rows.append({"ts": T0 + s + 0.4, "price": round(p, 2), "trade_id": None})
        return rows

    def run_at(self, now):
        from team import dash
        rows = [r for r in self.ticks() if r["ts"] <= now]
        keep = dash._ticks
        dash._ticks = lambda paths, tf, start, end: [r for r in rows if start <= r["ts"] <= end]
        try:
            return dash.structure(None, now, None)
        finally:
            dash._ticks = keep

    def test_zone_appears_only_after_the_move_completes(self):
        base = T0 + 60 * 300
        late = self.run_at(T0 + 6 * 3600 - 1)
        mine = [z for z in late["rule_zones"] if z["tf"] == 300 and z["t0"] == base]
        self.assertEqual(len(mine), 1)
        z = mine[0]
        self.assertEqual((z["kind"], z["status"]), ("demand", "active"))
        self.assertLess(z["lo"], z["hi"])
        self.assertGreater(z["created_ts"], base + 300)
        self.assertEqual([x for x in self.run_at(z["created_ts"] - 30)["rule_zones"] if x["t0"] == base], [])
        self.assertEqual(late["rule"]["impulse_atr"], 2.0)


if __name__ == "__main__":
    unittest.main()
