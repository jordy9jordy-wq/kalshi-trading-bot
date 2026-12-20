"""Chart dashboard. Read-only, this Mac only.

    python3 -m team.dash            # then open http://127.0.0.1:5080

It serves one page and a few GET endpoints. It reads the recorder, the lab and the bot through the same
read-only readers as the service, and the team's own events. Every other program's files are opened read-only.

It also asks Coinbase's public candle endpoint for 1-minute BTC volume and for minutes the recorder missed (kept in
memory, see chart_data.py; --offline turns this off).

The one thing it can write is the owner's hand-stamped zones, in its own file data/zones.db: POST /api/zones and
POST /api/zones/<id>/<delete|retire|restore|flip>. Any other POST, and every other method that changes something, is refused.
A POST must come from this page on this Mac (JSON body, local Host, local Origin).
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import chart_data as D
from . import chart_zones as Z
from . import zones as RZ
from . import snapshot as S
from .config import Paths
from .readers import Readers, many

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
TFS = (10, 15, 60, 180, 300, 900, 3600)
MAX_HOURS = 48.0
# Small candles are many: a 10-second view is capped so one request never builds more than a few thousand of them.
TF_MAX_HOURS = {10: 6.0, 15: 8.0, 3600: 96.0}
TRADE_GAP_S = 5.0  # two prices further apart than this are not used to count the trades between them


def build_candles(rows, tf: int) -> list[dict]:
    """Candles from (ts, price, trade_id) rows, oldest first. A bucket with no ticks is left out, not filled.

    Every size is built from the same ticks by the same rule, so a larger candle always equals its smaller ones put
    together. `trades` counts Coinbase trades in the bucket from the exchange's own running trade number; it is the
    number of trades, not volume. It is None when the recorder was not watching for more than a tenth of the bucket.
    """
    out: list[dict] = []
    cur = None
    prev_ts = prev_id = None
    for r in rows:
        ts, p, tid = r["ts"], r["price"], r.get("trade_id")
        b = (int(ts) // tf) * tf
        if cur is None or cur["time"] != b:
            last = cur
            cur = {"time": b, "open": p, "high": p, "low": p, "close": p, "n": 1, "trades": 0, "_dark": 0.0}
            out.append(cur)
        else:
            last = None
            cur["high"] = max(cur["high"], p)
            cur["low"] = min(cur["low"], p)
            cur["close"] = p
            cur["n"] += 1
        if prev_ts is None:
            cur["_dark"] += ts - b  # nothing is known about the part of the first bucket before the first price
        elif tid is not None and prev_id is not None and ts - prev_ts <= TRADE_GAP_S and tid >= prev_id:
            cur["trades"] += tid - prev_id
        else:
            # a hole in the feed: the trades in it cannot be placed in a bucket, so the time is marked as unseen
            cur["_dark"] += min(ts - prev_ts, ts - b)
            if last is not None and prev_ts >= last["time"]:
                last["_dark"] += last["time"] + tf - prev_ts
        prev_ts, prev_id = ts, tid
    for c in out:
        if c.pop("_dark") > 0.1 * tf:
            c["trades"] = None
    return out


def _ticks(paths: Paths, tf: int, start: float, end: float) -> list[dict]:
    db = paths.recorder_db()
    if not db:
        return []
    rows = many(db, "SELECT COALESCE(ts_exch, ts_recv) AS ts, price, trade_id FROM spot WHERE product = 'BTC-USD' "
                    "AND ts_recv >= ? AND ts_recv <= ? AND price IS NOT NULL ORDER BY ts_recv", (start, end))
    rows = [r for r in rows if r["ts"] >= start]  # a price received after `start` but traded before it belongs to an earlier candle
    rows.sort(key=lambda r: r["ts"])
    return rows


def candles(paths: Paths, tf: int, start: float, end: float, minutes: D.Minutes | None = None) -> list[dict]:
    """Candles built from the recorder's Coinbase BTC-USD ticks.

    A price is placed by the exchange's own trade time, not by when this Mac received it (about a second later).
    Checked against Coinbase's official 1-minute candles: with exchange time the closes agree; with receive time
    one price in 25 lands in the wrong minute.

    With `minutes` (Coinbase's own 1-minute candles) and a size of one minute or more, minutes the recorder missed
    are filled from Coinbase and marked, and each closed candle gets its traded volume. See chart_data.fill.
    """
    start = (int(start) // tf) * tf
    rows = _ticks(paths, tf, start, end)
    out = build_candles(rows, tf)
    if minutes is not None and tf >= 60:
        minutes.load(start, end)
        out = D.fill(out, out if tf == 60 else build_candles(rows, 60), tf, start, end, minutes)
        D.add_volume(out, tf, end, minutes)
    return out


RULE_KEEP = 4          # rule-drawn zones shown per side, nearest to the price first
RULE_DEAD_S = 7200     # and zones that died in the last two hours, so a fresh break or third tap can be seen


def structure(paths: Paths, now: float, minutes: D.Minutes | None) -> dict:
    """Things read off the last day of candles: prior highs and lows (chart_data.levels) and the zones the owner's
    drawing rules produce by themselves (team/zones.py, the same detector the prediction ledger uses).

    Rule zones are computed fresh from candles each time and never stored here. Nothing later than `now` is read.
    """
    start = (int(now - D.LEVEL_HOURS * 3600) // 900) * 900
    rows = _ticks(paths, 60, start, now)
    c1 = build_candles(rows, 60)
    if minutes is not None:
        minutes.load(start, now)
    by = {}
    for tf in (60, 300, 900):
        cs = c1 if tf == 60 else build_candles(rows, tf)
        by[tf] = D.fill(cs, c1, tf, start, now, minutes) if minutes is not None else cs
    lv = D.levels({tf: by[tf] for tf in D.LEVEL_TFS}, by[60], now)
    rz = []
    if by[60]:
        price = by[60][-1]["close"]
        zs = RZ.live_zones(by[900], by[300], by[60], now)
        for side in ("supply", "demand"):
            live = [z for z in zs if z["alive"] and z["side"] == side]
            live.sort(key=lambda z: abs((z["low"] + z["high"]) / 2 - price))
            rz += live[:RULE_KEEP]
        dead = [z for z in zs if not z["alive"] and z["dead_ts"] and now - z["dead_ts"] <= RULE_DEAD_S]
        rz += sorted(dead, key=lambda z: z["dead_ts"])[-6:]
        rz = [{"id": z["id"], "kind": z["side"], "tf": z["tf"], "t0": z["base_ts"], "created_ts": z["created_ts"],
               "lo": z["low"], "hi": z["high"], "mid": round((z["low"] + z["high"]) / 2, 2), "taps": z["taps"],
               "tap_times": z["tap_ts"], "status": "active" if z["alive"] else "dead", "reason": z["dead_reason"],
               "status_ts": z["dead_ts"], "unseen_s": z["gap_s"], "nested_in": z.get("nested_in")} for z in rz]
    return {"levels": lv, "rule_zones": rz,
            "rule": {"version": RZ.RULE_VERSION, "impulse_atr": RZ.IMPULSE_ATR, "impulse_candles": RZ.IMPULSE_CANDLES}}


def windows(paths: Paths, start: float, end: float) -> list[dict]:
    """Kalshi windows from the recorder's market list, with the settled result where the lab has stored it."""
    db = paths.recorder_db()
    if not db:
        return []
    ws = many(db, "SELECT ticker, open_ts, close_ts, strike FROM markets WHERE close_ts >= ? AND open_ts <= ? "
                  "AND ticker LIKE 'KXBTC15M%' ORDER BY close_ts", (start, end))
    res = {}
    try:
        for r in many(paths.tracker, "SELECT ticker, final, result FROM windows WHERE close_ts >= ? AND close_ts <= ?",
                      (start, end + 900)):
            res[r["ticker"]] = r
    except Exception:
        pass
    for w in ws:
        r = res.get(w["ticker"]) or {}
        w["result"] = r.get("result") if r.get("result") in ("yes", "no") else None
        w["final"] = r.get("final")
    return ws


def events(paths: Paths, after: int, limit: int) -> dict:
    if not os.path.exists(paths.team_db):
        return {"events": [], "service": "no team.db yet (start the data feed: python3 -m team.service)"}
    c = sqlite3.connect("file:" + urllib.parse.quote(paths.team_db) + "?mode=ro", uri=True, timeout=2)
    c.row_factory = sqlite3.Row
    try:
        if after <= 0:
            rows = c.execute("SELECT * FROM (SELECT * FROM events WHERE kind != 'minute' ORDER BY seq DESC LIMIT ?) "
                             "ORDER BY seq", (limit,)).fetchall()
        else:
            rows = c.execute("SELECT * FROM events WHERE seq > ? AND kind != 'minute' ORDER BY seq LIMIT ?",
                             (after, limit)).fetchall()
        out = []
        for r in rows:
            e = dict(r)
            e["data"] = json.loads(e["data"])
            out.append(e)
        last = c.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]
    finally:
        c.close()
    status = None
    try:
        with open(paths.status_file, "r", encoding="utf-8") as fh:
            status = json.load(fh)
    except Exception:
        pass
    return {"events": out, "last_seq": last, "status": status}


class Handler(BaseHTTPRequestHandler):
    paths: Paths = Paths()
    readers: Readers = Readers(Paths())
    zones: Z.Zones = Z.Zones(Paths())
    minutes: D.Minutes | None = None  # Coinbase 1-minute candles; None keeps the dashboard off the internet
    _structure: tuple = (0, {})
    flips: D.Flips = D.Flips()
    server_version = "research-team-dash/3"
    clock_offset: float = 0.0  # only set by --as-of, to look at recorded data as if it were that moment

    def log_message(self, *a) -> None:  # quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the page went away before the answer was sent

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, default=str).encode("utf-8"), "application/json")

    def do_GET(self) -> None:
        u = urllib.parse.urlsplit(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        now = time.time() - self.clock_offset
        try:
            if u.path in ("/", "/index.html"):
                with open(os.path.join(STATIC, "index.html"), "rb") as fh:
                    return self._send(200, fh.read(), "text/html; charset=utf-8")
            if u.path == "/lightweight-charts.js":
                with open(os.path.join(STATIC, "lightweight-charts.js"), "rb") as fh:
                    return self._send(200, fh.read(), "application/javascript")
            if u.path == "/api/candles":
                tf = int(q.get("tf", 60))
                if tf not in TFS:
                    return self._json({"error": "tf must be one of %s" % (TFS,)}, 400)
                cap = TF_MAX_HOURS.get(tf, MAX_HOURS)
                hours = min(float(q.get("hours", 6)), cap)
                since = float(q["since"]) if "since" in q else now - hours * 3600
                return self._json({"tf": tf, "now": now, "max_hours": cap,
                                   "candles": candles(self.paths, tf, max(since, now - cap * 3600), now, self.minutes),
                                   "volume_source": None if self.minutes is None else (self.minutes.error or "ok")})
            if u.path == "/api/liquidity":
                tf = int(q.get("tf", 60))
                if tf not in TFS:
                    return self._json({"error": "tf must be one of %s" % (TFS,)}, 400)
                cap = TF_MAX_HOURS.get(tf, MAX_HOURS)
                since = float(q["since"]) if "since" in q else now - min(float(q.get("hours", 6)), cap) * 3600
                return self._json({"tf": tf, "now": now, "rows": D.liquidity(self.paths.recorder_db(), tf, max(since, now - cap * 3600), now)})
            if u.path == "/api/flips":
                return self._json(dict(self.flips.recent(self.paths.recorder_db(), windows(self.paths, now - MAX_HOURS * 3600, now), now), now=now))
            if u.path == "/api/levels":
                key = int(now // 15)
                if Handler._structure[0] != key:
                    Handler._structure = (key, structure(self.paths, now, self.minutes))
                return self._json(dict(Handler._structure[1], now=now))
            if u.path == "/api/windows":
                hours = min(float(q.get("hours", 6)), MAX_HOURS)
                return self._json({"now": now, "windows": windows(self.paths, now - hours * 3600, now + 900)})
            if u.path == "/api/now":
                return self._json(S.build(self.readers, now, live=True, bot_state={"error": "not read by the dashboard", "source": "bot /api/state"}))
            if u.path == "/api/zones":
                return self._json({"now": now, "zones": self.zones.listing(now),
                                   "rules": {"tap_limit": Z.TAP_LIMIT, "break_tf": Z.BREAK_TF, "decay_s": Z.DECAY_S}})
            if u.path == "/api/events":
                return self._json(events(self.paths, int(q.get("after", 0)), min(int(q.get("limit", 60)), 500)))
            return self._json({"error": "not found"}, 404)
        except Exception as e:
            return self._json({"error": type(e).__name__ + ": " + str(e)[:200]}, 500)

    def _refuse(self) -> None:
        self._json({"error": "read-only: GET only"}, 405)

    def _local(self) -> bool:
        """True when a POST comes from this page on this Mac, not from some other site open in the browser."""
        ok = ("127.0.0.1", "localhost")
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        origin = self.headers.get("Origin")
        if host not in ok or self.client_address[0] != "127.0.0.1":
            return False
        if origin is not None and urllib.parse.urlsplit(origin).hostname not in ok:
            return False
        return (self.headers.get("Content-Type") or "").split(";")[0].strip() == "application/json"

    def do_POST(self) -> None:
        u = urllib.parse.urlsplit(self.path)
        parts = [x for x in u.path.split("/") if x]
        if parts[:2] != ["api", "zones"] or len(parts) not in (2, 4):
            return self._refuse()
        if not self._local():
            return self._json({"error": "refused: zones can only be changed from this page on this Mac"}, 403)
        now = time.time() - self.clock_offset
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 2000:
                return self._json({"error": "too large"}, 413)
            body = json.loads(self.rfile.read(n) or b"{}")
            if len(parts) == 2:
                out = self.zones.stamp(float(body["t"]), int(body["tf"]), now, str(body.get("anchor", "auto")), body.get("kind"))
            else:
                out = self.zones.change(parts[2], parts[3], now)
            return self._json(out)
        except Z.ZoneError as e:
            return self._json({"error": str(e)}, 400)
        except (KeyError, ValueError, TypeError) as e:
            return self._json({"error": "bad request: " + type(e).__name__}, 400)
        except Exception as e:
            return self._json({"error": type(e).__name__ + ": " + str(e)[:200]}, 500)

    do_PUT = do_DELETE = do_PATCH = _refuse


def main(argv=None) -> int:
    d = Paths()
    ap = argparse.ArgumentParser(description="Research team chart dashboard (read-only, local only)")
    ap.add_argument("--lab", default=d.lab)
    ap.add_argument("--bot-dir", default=d.bot_dir)
    ap.add_argument("--data", default=d.data)
    ap.add_argument("--port", type=int, default=5080)
    ap.add_argument("--offline", action="store_true", help="Do not ask Coinbase for volume or missing minutes")
    ap.add_argument("--as-of", type=float, default=None, help="Unix time to treat as now (for viewing recorded data)")
    a = ap.parse_args(argv)
    p = Paths(lab=a.lab, bot_dir=a.bot_dir, data=a.data)
    Handler.paths = p
    Handler.readers = Readers(p)
    Handler.zones = Z.Zones(p)
    if not a.offline:
        Handler.minutes = D.Minutes()
        Handler.zones.candles_fn = lambda tf, start, end: candles(p, tf, start, end, Handler.minutes)
    if a.as_of:
        Handler.clock_offset = time.time() - a.as_of
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)  # this Mac only, never the network
    print("Chart dashboard: http://127.0.0.1:%d   (writes only its own zones.db; Ctrl-C to stop)" % a.port, flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
