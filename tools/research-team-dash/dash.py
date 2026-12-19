"""Chart dashboard. Read-only, this Mac only.

    python3 -m team.dash            # then open http://127.0.0.1:5080

It serves one page and four GET endpoints. It reads the recorder, the lab and the bot through the same
read-only readers as the service, and the team's own events. It accepts no POST and changes nothing.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import snapshot as S
from .config import Paths
from .readers import Readers, many

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
TFS = (60, 300, 900)
MAX_HOURS = 48.0


def candles(paths: Paths, tf: int, start: float, end: float) -> list[dict]:
    """Candles built from the recorder's Coinbase BTC-USD ticks. A bucket with no ticks is left out, not filled."""
    db = paths.recorder_db()
    if not db:
        return []
    start = (int(start) // tf) * tf
    rows = many(db, "SELECT ts_recv, price FROM spot WHERE product = 'BTC-USD' AND ts_recv >= ? AND ts_recv <= ? "
                    "AND price IS NOT NULL ORDER BY ts_recv", (start, end))
    out: list[dict] = []
    cur = None
    for r in rows:
        b = (int(r["ts_recv"]) // tf) * tf
        p = r["price"]
        if cur is None or cur["time"] != b:
            cur = {"time": b, "open": p, "high": p, "low": p, "close": p, "n": 1}
            out.append(cur)
        else:
            cur["high"] = max(cur["high"], p)
            cur["low"] = min(cur["low"], p)
            cur["close"] = p
            cur["n"] += 1
    return out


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
    server_version = "research-team-dash/1"
    clock_offset: float = 0.0  # only set by --as-of, to look at recorded data as if it were that moment

    def log_message(self, *a) -> None:  # quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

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
                hours = min(float(q.get("hours", 6)), MAX_HOURS)
                since = float(q["since"]) if "since" in q else now - hours * 3600
                return self._json({"tf": tf, "now": now, "candles": candles(self.paths, tf, max(since, now - MAX_HOURS * 3600), now)})
            if u.path == "/api/windows":
                hours = min(float(q.get("hours", 6)), MAX_HOURS)
                return self._json({"now": now, "windows": windows(self.paths, now - hours * 3600, now + 900)})
            if u.path == "/api/now":
                return self._json(S.build(self.readers, now, live=True, bot_state={"error": "not read by the dashboard", "source": "bot /api/state"}))
            if u.path == "/api/events":
                return self._json(events(self.paths, int(q.get("after", 0)), min(int(q.get("limit", 60)), 500)))
            return self._json({"error": "not found"}, 404)
        except Exception as e:
            return self._json({"error": type(e).__name__ + ": " + str(e)[:200]}, 500)

    def _refuse(self) -> None:
        self._json({"error": "read-only: GET only"}, 405)

    do_POST = do_PUT = do_DELETE = do_PATCH = _refuse


def main(argv=None) -> int:
    d = Paths()
    ap = argparse.ArgumentParser(description="Research team chart dashboard (read-only, local only)")
    ap.add_argument("--lab", default=d.lab)
    ap.add_argument("--bot-dir", default=d.bot_dir)
    ap.add_argument("--data", default=d.data)
    ap.add_argument("--port", type=int, default=5080)
    ap.add_argument("--as-of", type=float, default=None, help="Unix time to treat as now (for viewing recorded data)")
    a = ap.parse_args(argv)
    p = Paths(lab=a.lab, bot_dir=a.bot_dir, data=a.data)
    Handler.paths = p
    Handler.readers = Readers(p)
    if a.as_of:
        Handler.clock_offset = time.time() - a.as_of
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)  # this Mac only, never the network
    print("Chart dashboard: http://127.0.0.1:%d   (read-only; Ctrl-C to stop)" % a.port, flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
