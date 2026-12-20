"""Stage 1 of the chart work: candle sizes built from one tick stream."""
import random
import unittest

from team.dash import TFS, build_candles


def ticks(start, seconds, seed=1, skip=()):
    rnd = random.Random(seed)
    p, tid, out = 47000.0, 1000, []
    for s in range(seconds):
        p += rnd.uniform(-3, 3)
        tid += rnd.randint(0, 6)
        if any(a <= s < b for a, b in skip):
            continue
        out.append({"ts": start + s + 0.4, "price": round(p, 2), "trade_id": tid})
    return out


def merge(cs, tf):
    out = {}
    for c in cs:
        b = c["time"] // tf * tf
        g = out.get(b)
        if g is None:
            out[b] = dict(c, time=b)
        else:
            g["high"] = max(g["high"], c["high"]); g["low"] = min(g["low"], c["low"]); g["close"] = c["close"]
            g["n"] += c["n"]
            g["trades"] = None if g["trades"] is None or c["trades"] is None else g["trades"] + c["trades"]
    return [out[k] for k in sorted(out)]


class Candles(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual(TFS, (10, 15, 60, 180, 300, 900, 3600))

    def test_larger_equals_smaller_put_together(self):
        rows = ticks(1797660000, 3 * 3600)
        built = {tf: build_candles(rows, tf) for tf in TFS}
        for small, big in ((10, 60), (15, 60), (60, 180), (60, 300), (180, 900), (300, 900), (10, 900), (15, 300), (900, 3600), (180, 3600)):
            self.assertEqual(merge(built[small], big), built[big], "%s -> %s" % (small, big))

    def test_trade_count_is_exact_without_gaps(self):
        rows = ticks(1797660000, 1800)
        for tf in TFS:
            cs = build_candles(rows, tf)
            self.assertEqual(sum(c["trades"] for c in cs[1:]) + cs[0]["trades"], rows[-1]["trade_id"] - rows[0]["trade_id"])

    def test_gap_is_left_empty_and_count_unknown(self):
        rows = ticks(1797660000, 1800, skip=((600, 900),))  # recorder off for five minutes
        cs = build_candles(rows, 60)
        times = {c["time"] for c in cs}
        for m in range(11, 15):
            self.assertNotIn(1797660000 + m * 60, times)  # no candle is invented for a dark minute
        after = next(c for c in cs if c["time"] == 1797660000 + 900)
        self.assertIsNotNone(after["trades"])  # the gap ended exactly on its edge, so this minute was fully seen
        rows2 = ticks(1797660000, 1800, skip=((600, 930),))
        cs2 = build_candles(rows2, 60)
        half = next(c for c in cs2 if c["time"] == 1797660000 + 900)
        self.assertIsNone(half["trades"])  # half of this minute was dark: no count is given
        self.assertLess(sum(c["trades"] or 0 for c in cs2), rows2[-1]["trade_id"] - rows2[0]["trade_id"])

    def test_short_pause_keeps_count(self):
        rows = ticks(1797660000, 600, skip=((100, 103),))  # a three-second pause is normal
        cs = build_candles(rows, 10)
        self.assertTrue(all(c["trades"] is not None for c in cs))


if __name__ == "__main__":
    unittest.main()
