"""Supply and demand zones stamped by hand on the chart, with tap counts.

This file draws nothing and decides nothing about trades. It stores the zones the owner stamps, and counts, by fixed
rules, how often price came back to each one. The rules are the owner's (19 Dec 2026):

- a zone comes from one base candle on 15m, 5m or 1m: wick-to-body by default (demand: low up to the top of the
  body; supply: high down to the bottom of the body), the full high-to-low range when the base candle is small, or
  body only when asked;
- it is retired when a 5-minute candle closes beyond its far edge (a wick through it is not a break), on its third
  tap, or, for 1m and 5m zones, when it has gone 90 minutes without a tap.

Measured on one year of Coinbase candles, zones held about as often on a third tap as on a first, so "retired on the
third tap" is the owner's rule shown as a label, not a finding. See chart/tap_results.txt in the project files.

The only file written is zones.db in this program's own data folder. (team/zones.py is the ledger's zone detector, a separate file.)
"""
from __future__ import annotations

import os
import sqlite3
import statistics
import threading
import uuid

from .config import Paths
from .readers import many

ZONE_TFS = (60, 300, 900)
ANCHORS = ("auto", "wick_body", "full", "body")
KINDS = ("demand", "supply")
TAP_LIMIT = 3            # the owner's rule: the third tap retires a zone
BREAK_TF = 300           # a break needs a 5-minute candle to close beyond the far edge
DECAY_S = 5400           # 1m and 5m zones with no tap for 90 minutes are cleared (six 15-minute windows)
SMALL_RATIO = 0.5        # a base candle under half the usual range of the 20 before it is "small": use its full range
AWAY_MIN_FRAC = 0.0003   # price must leave the zone by its own height, and by at least 0.03% of price, before a tap counts
TRACK_HOURS = 48.0

_SCHEMA = """
CREATE TABLE IF NOT EXISTS zones (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, tf INTEGER NOT NULL, t0 REAL NOT NULL, lo REAL NOT NULL, hi REAL NOT NULL,
  anchor TEXT NOT NULL, base_open REAL, base_high REAL, base_low REAL, base_close REAL, base_n INTEGER,
  created_ts REAL NOT NULL, price_at_stamp REAL, manual TEXT, manual_ts REAL, note TEXT);
"""


class ZoneError(ValueError):
    pass


def shape(candle: dict, kind: str, anchor: str, usual_range: float | None) -> tuple[float, float, str]:
    """The price range of a zone from its base candle. Returns (lo, hi, the anchor actually used)."""
    o, h, l, c = candle["open"], candle["high"], candle["low"], candle["close"]
    used = anchor
    if anchor == "auto":
        small = usual_range is not None and usual_range > 0 and (h - l) < SMALL_RATIO * usual_range
        used = "full" if small else "wick_body"
    if used == "full":
        lo, hi = l, h
    elif used == "body":
        lo, hi = min(o, c), max(o, c)
    elif kind == "demand":
        lo, hi = l, max(o, c)       # the far wick is always kept: it is the line that says the zone failed
    else:
        lo, hi = min(o, c), h
    if hi - lo <= 0:                # a candle with no body, or one flat price: fall back to its full range
        lo, hi, used = l, h, "full"
    if hi - lo <= 0:
        raise ZoneError("that candle is a single price, so it has no range to make a zone from")
    return lo, hi, used


def track(zone: dict, ticks, state: dict | None = None) -> dict:
    """Walk prices (ts, price), oldest first, and update a zone's taps and status. Pure: same prices, same answer.

    state carries the walk between calls so new prices can be added without starting again.
    """
    demand = zone["kind"] == "demand"
    lo, hi = zone["lo"], zone["hi"]
    start = zone["t0"] + zone["tf"]                      # the zone exists from the close of its base candle
    away_by = max(hi - lo, AWAY_MIN_FRAC * hi)
    s = state or {"armed": False, "taps": [], "status": "active", "status_ts": None, "reason": None,
                  "bucket": None, "close": None, "last_ts": start - 1e-6}
    if s["status"] != "active":
        return s
    for ts, p in ticks:
        if ts < start or ts <= s["last_ts"]:
            continue
        b = int(ts // BREAK_TF) * BREAK_TF
        if s["bucket"] is not None and b != s["bucket"]:
            through = s["close"] < lo if demand else s["close"] > hi
            if through:
                s.update(status="broken", status_ts=s["bucket"] + BREAK_TF,
                         reason="a 5-minute candle closed beyond the far edge")
                return s
        if zone["tf"] <= 300 and not s["taps"] and ts - start > DECAY_S:
            s.update(status="expired", status_ts=start + DECAY_S, reason="no tap in 90 minutes")
            return s
        s["bucket"], s["close"], s["last_ts"] = b, p, ts
        inside = p <= hi if demand else p >= lo
        away = p >= hi + away_by if demand else p <= lo - away_by
        if not s["armed"]:
            if away:
                s["armed"] = True
        elif inside:
            s["taps"].append(ts)
            s["armed"] = False
            if len(s["taps"]) >= TAP_LIMIT:
                s.update(status="exhausted", status_ts=ts, reason="third tap (your rule)")
                return s
    return s


class Zones:
    def __init__(self, paths: Paths) -> None:
        self.paths = paths
        self.path = os.path.join(paths.data, "zones.db")
        self._lock = threading.Lock()
        self._state: dict[tuple, dict] = {}
        self.candles_fn = None  # set by the dashboard: (tf, start, end) -> candles with the recorder's missed minutes filled

    # ---- own storage (the one file this program writes) ----
    def _db(self) -> sqlite3.Connection:
        os.makedirs(self.paths.data, exist_ok=True)
        c = sqlite3.connect(self.path, timeout=5)
        c.row_factory = sqlite3.Row
        c.executescript(_SCHEMA)
        return c

    def _rows(self, include_deleted: bool = False) -> list[dict]:
        if not os.path.exists(self.path):
            return []
        c = self._db()
        try:
            q = "SELECT * FROM zones" + ("" if include_deleted else " WHERE manual IS NULL OR manual != 'deleted'")
            return [dict(r) for r in c.execute(q + " ORDER BY created_ts")]
        finally:
            c.close()

    # ---- recorder prices, read-only ----
    def _ticks(self, start: float, end: float) -> list[tuple]:
        db = self.paths.recorder_db()
        if not db:
            return []
        rows = many(db, "SELECT COALESCE(ts_exch, ts_recv) AS ts, price FROM spot WHERE product = 'BTC-USD' "
                        "AND ts_recv > ? AND ts_recv <= ? AND price IS NOT NULL ORDER BY ts_recv", (start, end))
        out = [(r["ts"], r["price"]) for r in rows]
        out.sort()
        return out

    def _base(self, tf: int, t0: float, now: float):
        """The base candle and the usual range of the 20 candles before it, from recorded prices."""
        from .dash import build_candles
        rows = [{"ts": ts, "price": p, "trade_id": None} for ts, p in self._ticks(t0 - 21 * tf - 5, min(now, t0 + tf + 5))]
        cs = build_candles([r for r in rows if t0 - 20 * tf <= r["ts"] < t0 + tf], tf)
        if self.candles_fn is not None:
            # the candles the chart shows: the recorder's, with minutes it missed filled from Coinbase's 1-minute candles
            cs = [c for c in self.candles_fn(tf, t0 - 20 * tf, min(now, t0 + tf)) if c["time"] <= t0]
        base = next((c for c in cs if c["time"] == t0), None)
        before = [c["high"] - c["low"] for c in cs if c["time"] < t0]
        usual = statistics.median(before) if len(before) >= 5 else None
        return base, usual

    # ---- actions ----
    def stamp(self, t: float, tf: int, now: float, anchor: str = "auto", kind: str | None = None) -> dict:
        if tf not in ZONE_TFS:
            raise ZoneError("zone size must be 1m, 5m or 15m")
        if anchor not in ANCHORS:
            raise ZoneError("unknown anchor")
        if kind is not None and kind not in KINDS:
            raise ZoneError("kind must be demand or supply")
        t0 = float((int(t) // tf) * tf)
        if t0 > now:
            raise ZoneError("that candle has not started yet")
        if t0 + tf > now:
            raise ZoneError("that %s candle has not closed yet; stamp it after it closes" % {60: "1m", 300: "5m", 900: "15m"}[tf])
        base, usual = self._base(tf, t0, now)
        if base is None:
            raise ZoneError("the recorder has no prices for that candle, so there is nothing to stamp")
        last = self._ticks(now - 60, now)
        price = last[-1][1] if last else base["close"]
        if kind is None:                                  # below the current price it is demand, above it supply
            kind = "demand" if (base["high"] + base["low"]) / 2 <= price else "supply"
        lo, hi, used = shape(base, kind, anchor, usual)
        with self._lock:
            c = self._db()
            try:
                dup = c.execute("SELECT id FROM zones WHERE tf = ? AND t0 = ? AND kind = ? AND lo = ? AND hi = ? "
                                "AND manual IS NULL", (tf, t0, kind, lo, hi)).fetchone()
                if dup:
                    return {"id": dup["id"], "duplicate": True}
                zid = "z_" + uuid.uuid4().hex[:10]
                c.execute("INSERT INTO zones (id, kind, tf, t0, lo, hi, anchor, base_open, base_high, base_low, base_close, "
                          "base_n, created_ts, price_at_stamp) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (zid, kind, tf, t0, lo, hi, used, base["open"], base["high"], base["low"], base["close"],
                           base["n"], now, price))
                c.commit()
            finally:
                c.close()
        return {"id": zid, "duplicate": False}

    def change(self, zid: str, action: str, now: float) -> dict:
        with self._lock:
            c = self._db()
            try:
                r = c.execute("SELECT * FROM zones WHERE id = ?", (zid,)).fetchone()
                if r is None:
                    raise ZoneError("no such zone")
                if action == "delete":
                    c.execute("UPDATE zones SET manual = 'deleted', manual_ts = ? WHERE id = ?", (now, zid))
                elif action == "retire":
                    c.execute("UPDATE zones SET manual = 'retired', manual_ts = ? WHERE id = ?", (now, zid))
                elif action == "restore":
                    c.execute("UPDATE zones SET manual = NULL, manual_ts = NULL WHERE id = ?", (zid,))
                elif action == "flip":
                    kind = "supply" if r["kind"] == "demand" else "demand"
                    base = {"open": r["base_open"], "high": r["base_high"], "low": r["base_low"], "close": r["base_close"]}
                    lo, hi, _ = shape(base, kind, r["anchor"], None)
                    c.execute("UPDATE zones SET kind = ?, lo = ?, hi = ? WHERE id = ?", (kind, lo, hi, zid))
                else:
                    raise ZoneError("unknown action")
                c.commit()
            finally:
                c.close()
        return {"id": zid, "ok": True}

    def listing(self, now: float) -> list[dict]:
        """Every zone that is not deleted, with its taps and status as of `now`. Never looks past `now`."""
        zs = self._rows()
        if not zs:
            return []
        floor = now - TRACK_HOURS * 3600
        with self._lock:
            keys = {}
            for z in zs:
                k = (z["id"], z["kind"], z["lo"], z["hi"])
                st = self._state.get(k)
                if st is not None and st["last_ts"] > now:   # the clock was moved back (--as-of): start again
                    st = None
                keys[z["id"]] = (k, st)
            live = [(z, keys[z["id"]]) for z in zs if keys[z["id"]][1] is None or keys[z["id"]][1]["status"] == "active"]
            if live:
                since = min((st["last_ts"] if st else z["t0"] + z["tf"]) for z, (_, st) in live)
                ticks = self._ticks(max(since, floor) - 2, now)
                for z, (k, st) in live:
                    self._state[k] = track(z, ticks, st)
            out = []
            for z in zs:
                st = self._state[keys[z["id"]][0]]
                d = dict(z)
                d.update(taps=len(st["taps"]), tap_times=list(st["taps"]), status=st["status"], status_ts=st["status_ts"],
                         reason=st["reason"], mid=(z["lo"] + z["hi"]) / 2,
                         hindsight_s=max(0.0, z["created_ts"] - (z["t0"] + z["tf"])),
                         tracked_from=max(z["t0"] + z["tf"], floor))
                if z["manual"] == "retired":
                    d.update(status="retired", status_ts=z["manual_ts"], reason="retired by hand")
                out.append(d)
            return out
