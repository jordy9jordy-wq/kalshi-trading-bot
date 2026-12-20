"""What the chart shows besides the recorder's own candles: BTC volume, outage fill, Kalshi liquidity, highs and lows.

Nothing here writes a file. Three sources, each read-only:
- Coinbase's public 1-minute BTC-USD candles (one GET endpoint, no key, kept in memory only). They give real traded
  volume, which the recorder does not save, and prices for minutes the recorder missed.
- the recorder's Kalshi order book and Kalshi trade counts, through the read-only reader;
- the candles themselves, for prior highs and lows.

Every function takes `now` and uses nothing later than it, so the same code serves live use and a look at recorded data.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.request

from .readers import many

HOST = "api.exchange.coinbase.com"
URL = "https://" + HOST + "/products/BTC-USD/candles?granularity=60&start=%d&end=%d"
CHUNK = 300          # Coinbase returns at most 300 candles a call
RETRY_S = 30.0       # after a failed call, wait this long before asking again
TAIL_S = 5.0         # the newest minutes are asked for again at most this often
PIVOT_SIDE = 2       # a high counts as a swing high when the 2 candles on each side are lower
LEVEL_TFS = (300, 900)
LEVEL_HOURS = 24.0
LEVEL_TOL = 0.0003   # highs within 0.03% of each other are shown as one level
FLIP_WRONG = 0.95    # a flip: the market's mid price was at least 95% on the side that lost ...
FLIP_LAST_S = 300    # ... at the end of one of the last 5 minutes before the close
FLIP_MIN_MINUTES = 3 # a window with fewer recorded minutes than this in that stretch is "not seen", not "no flip"


def _get(start: int, end: int) -> list:
    req = urllib.request.Request(URL % (start, end), method="GET", headers={"User-Agent": "chart-dashboard"})
    with urllib.request.urlopen(req, timeout=6) as r:
        return json.loads(r.read().decode("utf-8"))


class Minutes:
    """Coinbase 1-minute candles by minute start, kept in memory. `fetch(start, end)` can be swapped in tests."""

    def __init__(self, fetch=_get) -> None:
        self.fetch = fetch
        self.m: dict[int, dict] = {}        # closed minutes only; these never change
        self.asked: set[int] = set()        # closed minutes already asked for (Coinbase leaves out minutes with no trade)
        self.error: str | None = None
        self._fail_ts = 0.0
        self._tail_ts = 0.0
        self._lock = threading.Lock()

    def load(self, start: float, now: float) -> None:
        """Make sure every closed minute from `start` to `now` has been asked for. Never raises."""
        a = (int(start) // 60) * 60
        last = (int(now) // 60) * 60 - 60                      # newest minute that has closed
        with self._lock:
            if time.time() - self._fail_ts < RETRY_S:
                return
            want = [t for t in range(a, last + 60, 60) if t not in self.asked]
            if not want or (want[0] >= last - 60 and time.time() - self._tail_ts < TAIL_S):
                return
            self._tail_ts = time.time()
            try:
                i = 0
                while i < len(want):
                    s = want[i]
                    e = min(s + (CHUNK - 1) * 60, last)
                    for row in self.fetch(s, e):
                        t = int(row[0])
                        if s <= t <= e:
                            self.m[t] = {"time": t, "low": float(row[1]), "high": float(row[2]), "open": float(row[3]),
                                         "close": float(row[4]), "vol": float(row[5])}
                    # A minute that closed moments ago may not be published yet, so only minutes older than three
                    # minutes are taken as "no trade" when Coinbase leaves them out; newer ones are asked for again.
                    self.asked.update(t for t in range(s, e + 60, 60) if t in self.m or t + 180 <= now)
                    while i < len(want) and want[i] <= e:
                        i += 1
                self.error = None
            except Exception as ex:
                self.error = type(ex).__name__ + ": " + str(ex)[:120]
                self._fail_ts = time.time()

    def get(self, t: int, now: float) -> dict | None:
        c = self.m.get(t)
        return c if c is not None and t + 60 <= now else None


def fill(tick_tf: list[dict], tick_1m: list[dict], tf: int, start: float, now: float, minutes: Minutes) -> list[dict]:
    """Candles of `tf` (60 or more) with the recorder's missing minutes taken from Coinbase.

    A minute the recorder has any price for stays the recorder's. A minute it has none for is taken from Coinbase when
    Coinbase traded in it (volume above zero; during an exchange halt Coinbase repeats a flat price, which is not
    used). A candle that holds such minutes carries `fill`, the number of them, and its trade count is unknown.
    A candle with no filled minute is returned exactly as the recorder built it.
    """
    own = {c["time"]: c for c in tick_tf}
    m1 = {c["time"]: c for c in tick_1m}
    out = []
    b = (int(start) // tf) * tf
    while b <= now:
        parts, filled = [], 0
        for t in range(b, b + tf, 60):
            if t in m1:
                parts.append(m1[t])
            else:
                c = minutes.get(t, now)
                if c is not None and c["vol"] > 0:
                    parts.append(c)
                    filled += 1
        if filled:
            base = own.get(b)
            out.append({"time": b, "open": parts[0]["open"], "high": max(p["high"] for p in parts),
                        "low": min(p["low"] for p in parts), "close": parts[-1]["close"],
                        "n": base["n"] if base else 0, "trades": None, "fill": filled})
        elif b in own:
            out.append(own[b])
        b += tf
    return out


def add_volume(candles: list[dict], tf: int, now: float, minutes: Minutes) -> None:
    """Adds `vol` (BTC traded on Coinbase) to candles of 60 s or more. None when a minute of the candle is unknown.

    The candle still forming gets None: its volume so far would look small next to finished candles.
    """
    for c in candles:
        if c["time"] + tf > now:
            c["vol"] = None
            continue
        tot = 0.0
        for t in range(c["time"], c["time"] + tf, 60):
            if t in minutes.m:
                tot += minutes.m[t]["vol"]
            elif t not in minutes.asked:
                tot = None
                break                                   # asked and absent means Coinbase had no trade that minute: zero
        c["vol"] = tot


def liquidity(db: str | None, tf: int, start: float, now: float) -> list[dict]:
    """Kalshi BTC 15-minute market per candle: average spread and resting size near the top, and contracts traded.

    Size is the recorder's own `depth_yes_3c` / `depth_no_3c`: resting bids for YES and for NO within 3 cents of the
    best. A candle with no book rows is left out. Traded contracts come from the recorder's per-second trade counts.
    """
    if not db:
        return []
    start = (int(start) // tf) * tf
    rows = many(db, "SELECT CAST(ts_recv / ? AS INTEGER) * ? AS time, COUNT(*) AS n, AVG(yes_ask - yes_bid) AS spread, "
                    "AVG(depth_yes_3c) AS yes_3c, AVG(depth_no_3c) AS no_3c FROM book WHERE ts_recv >= ? AND ts_recv <= ? "
                    "AND ticker LIKE 'KXBTC15M%' AND yes_bid IS NOT NULL AND yes_ask IS NOT NULL GROUP BY 1 ORDER BY 1",
                (tf, tf, start, now))
    traded = {}
    try:
        for r in many(db, "SELECT CAST(sec / ? AS INTEGER) * ? AS time, SUM(c_yes) AS y, SUM(c_no) AS n FROM trades_sec "
                          "WHERE sec >= ? AND sec <= ? GROUP BY 1", (tf, tf, start, now)):
            traded[r["time"]] = (r["y"] or 0.0, r["n"] or 0.0)
    except Exception:
        pass                                              # an older recorder file has no trade counts
    out = []
    for r in rows:
        y, n = traded.get(r["time"], (None, None))
        out.append({"time": int(r["time"]), "n": r["n"], "spread": None if r["spread"] is None else round(r["spread"], 4),
                    "yes_3c": None if r["yes_3c"] is None else round(r["yes_3c"]),
                    "no_3c": None if r["no_3c"] is None else round(r["no_3c"]),
                    "traded_yes": None if y is None else round(y), "traded_no": None if n is None else round(n)})
    return out


def pivots(candles: list[dict], tf: int, now: float) -> list[dict]:
    """Swing highs and lows: a candle whose high (low) is beyond the PIVOT_SIDE candles on each side, all closed."""
    cs = [c for c in candles if c["time"] + tf <= now]
    out = []
    k = PIVOT_SIDE
    for i in range(k, len(cs) - k):
        c = cs[i]
        near = cs[i - k:i] + cs[i + 1:i + k + 1]
        if cs[i + k]["time"] - cs[i - k]["time"] != 2 * k * tf:
            continue                                      # a hole beside the candle: its neighbours are not really its neighbours
        if all(c["high"] > o["high"] for o in near):
            out.append({"side": "high", "price": c["high"], "t": c["time"], "tf": tf, "seen": cs[i + k]["time"] + tf})
        if all(c["low"] < o["low"] for o in near):
            out.append({"side": "low", "price": c["low"], "t": c["time"], "tf": tf, "seen": cs[i + k]["time"] + tf})
    return out


def levels(by_tf: dict[int, list[dict]], fine: list[dict], now: float, keep: int = 4) -> list[dict]:
    """Prior highs above the price and lows below it that price has not traded through since they formed.

    `by_tf` holds 5m and 15m candles, `fine` the smallest candles available for checking what traded later.
    Highs (lows) within 0.03% of each other become one level at the furthest price, with `count` how many.
    These are places where stop orders commonly rest; the BTC order book is not recorded, so no size is known.
    """
    if not fine:
        return []
    price = fine[-1]["close"]
    found = []
    for tf, cs in by_tf.items():
        for p in pivots(cs, tf, now):
            later = [c for c in fine if c["time"] >= p["t"] + tf]
            if p["side"] == "high":
                swept = any(c["high"] > p["price"] for c in later)
                ok = p["price"] > price
            else:
                swept = any(c["low"] < p["price"] for c in later)
                ok = p["price"] < price
            if ok and not swept:
                found.append(p)
    out = []
    for side in ("high", "low"):
        ps = sorted((p for p in found if p["side"] == side), key=lambda p: p["price"], reverse=(side == "low"))
        groups: list[dict] = []
        for p in ps:                                       # nearest to the price first
            g = groups[-1] if groups else None
            if g is not None and abs(p["price"] - g["edge"]) <= LEVEL_TOL * p["price"]:
                g["count"] += 0 if any(abs(p["t"] - t) < 900 for t in g["times"]) else 1   # the same swing seen on 5m and 15m is one
                g["times"].append(p["t"])
                g["price"] = p["price"]                    # the furthest one: stops sit beyond all of them
                g["edge"] = p["price"]
                g["t"] = min(g["t"], p["t"])
                g["tf"] = max(g["tf"], p["tf"])
            else:
                groups.append({"side": side, "price": p["price"], "edge": p["price"], "t": p["t"], "tf": p["tf"],
                               "count": 1, "times": [p["t"]]})
        for g in groups[:keep]:
            out.append({"side": g["side"], "price": g["price"], "t": g["t"], "tf": g["tf"], "count": g["count"],
                        "away": round(abs(g["price"] - price), 2)})
    return out


def flip_of(rows: list[dict], close_ts: float, result: str) -> dict:
    """Whether one settled window was a late flip, from its Kalshi book rows ({"ts", "yes_bid", "yes_ask"}).

    The same test as the one-year catalog (late_flips.csv): the mid quote at the end of each of the last five
    minutes, against the side that lost. `seen` is False when too few of those minutes were recorded to say.
    """
    last = {}
    for r in rows:
        left = close_ts - r["ts"]
        if 0 < left <= FLIP_LAST_S and r["yes_bid"] is not None and r["yes_ask"] is not None:
            m = int((left - 1e-9) // 60) + 1                      # 1 = the final minute
            if m not in last or r["ts"] > last[m][0]:
                last[m] = (r["ts"], (r["yes_bid"] + r["yes_ask"]) / 2)
    if len(last) < FLIP_MIN_MINUTES:
        return {"seen": False, "flip": False, "peak_wrong": None, "minutes_left": None}
    wrong = {m: (1 - mid if result == "yes" else mid) for m, (_, mid) in last.items()}
    m = max(wrong, key=lambda k: (wrong[k], -k))
    return {"seen": True, "flip": wrong[m] >= FLIP_WRONG, "peak_wrong": round(wrong[m], 4), "minutes_left": m}


class Flips:
    """Late flips among recently settled windows. A settled window never changes, so each is worked out once."""

    def __init__(self) -> None:
        self.done: dict[str, dict] = {}
        self._lock = threading.Lock()

    def recent(self, db: str | None, windows: list[dict], now: float, hours: float = 14.0) -> dict:
        """`windows` as dash.windows gives them (ticker, open_ts, close_ts, result). Only closed windows count."""
        out = []
        for w in windows:
            if w["close_ts"] > now or not db:
                continue
            with self._lock:
                e = self.done.get(w["ticker"])
            if e is None:
                if w.get("result") not in ("yes", "no"):
                    out.append({"ticker": w["ticker"], "close_ts": w["close_ts"], "result": None, "seen": False,
                                "flip": False, "peak_wrong": None, "minutes_left": None})
                    continue
                rows = many(db, "SELECT ts_recv AS ts, yes_bid, yes_ask FROM book WHERE ticker = ? AND ts_recv >= ? "
                                "AND ts_recv < ? ORDER BY ts_recv", (w["ticker"], w["close_ts"] - FLIP_LAST_S, w["close_ts"]))
                e = dict(flip_of(rows, w["close_ts"], w["result"]), ticker=w["ticker"], close_ts=w["close_ts"],
                         result=w["result"])
                with self._lock:
                    self.done[w["ticker"]] = e
            out.append(e)
        flips = [e for e in out if e["flip"]]
        span = [e for e in out if e["close_ts"] > now - hours * 3600]
        last = max((e["close_ts"] for e in flips), default=None)
        return {"hours": hours, "flips": flips, "last_flip_ts": last,
                "in_span": sum(1 for e in span if e["flip"]),
                "windows_expected": int(hours * 4), "windows_seen": sum(1 for e in span if e["seen"]),
                "rule": {"wrong": FLIP_WRONG, "last_s": FLIP_LAST_S}}
