"""Posts the data feed's events to the owner's private Discord server. Text only, no AI model, no cost.

    python3 -m team.discord_feed            # run until stopped
    python3 -m team.discord_feed --check    # check the token and server, post nothing

What it does: reads new events from the team's own database (read-only) and posts short messages to three
channels it creates under one category. What it cannot do: it has no code to read the lab, the bot, a key
file or Kalshi, and it never prints the bot token. Messages are information, not trade advice.

The token is read from ~/.config/research-team/discord_token (a file only the owner can read).
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from .config import Paths

API = "https://discord.com/api/v10"
TOKEN_FILE = os.path.expanduser("~/.config/research-team/discord_token")
CATEGORY = "BTC desk"
CHANNELS = {"windows": "window-results", "signals": "lab-signals", "health": "data-health"}
TOPICS = {"windows": "Each 15-minute Kalshi BTC window: the line, and how it settled. Information only.",
          "signals": "What the lab's strategies are doing. None has made money after fees in backtests.",
          "health": "Data feeds stopping and coming back."}
UA = "DiscordBot (https://github.com/discord/discord-api-docs, 1.0) research-team-feed"
MAX_CATCH_UP = 12          # after a long stop, post only the newest events instead of flooding the server
MAX_AGE_S = 3600.0         # events older than this are skipped at start-up


class DiscordError(RuntimeError):
    pass


def read_token(path: str = TOKEN_FILE) -> str:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            t = fh.read().strip()
    except FileNotFoundError:
        raise DiscordError("no token file at %s (see the setup steps)" % path)
    if len(t) < 40 or " " in t or "\n" in t:
        raise DiscordError("the token file does not look like a Discord bot token (wrong thing copied?)")
    return t


class Discord:
    def __init__(self, token: str, api: str = API) -> None:
        u = urllib.parse.urlsplit(api)
        if not (api == API or (u.scheme == "http" and u.hostname == "127.0.0.1")):  # the second form is for tests
            raise DiscordError("refused: unknown API address")
        self._token = token
        self.api = api
        self._opener = urllib.request.build_opener()

    def __repr__(self) -> str:  # never show the token
        return "Discord(api=%r)" % self.api

    def call(self, method: str, path: str, body: dict | None = None, tries: int = 4):
        data = None if body is None else json.dumps(body).encode("utf-8")
        for attempt in range(tries):
            req = urllib.request.Request(self.api + path, data=data, method=method, headers={
                "Authorization": "Bot " + self._token, "Content-Type": "application/json", "User-Agent": UA})
            try:
                with self._opener.open(req, timeout=10) as r:
                    raw = r.read()
                    return json.loads(raw.decode("utf-8")) if raw else None
            except urllib.error.HTTPError as e:
                text = e.read().decode("utf-8", "replace")[:300]
                if e.code == 429:  # rate limited: wait as long as Discord says, then try again
                    try:
                        wait = float(json.loads(text).get("retry_after", 1.0))
                    except Exception:
                        wait = 1.0
                    time.sleep(min(wait, 30.0) + 0.1)
                    continue
                if e.code >= 500 and attempt + 1 < tries:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                hint = {401: "the token was rejected (reset it and save it again)",
                        403: "the bot lacks a permission (invite it again with the listed permissions)",
                        404: "not found"}.get(e.code, "")
                raise DiscordError("Discord %s %s -> %d %s %s" % (method, path, e.code, hint, text))
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                if attempt + 1 < tries:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                raise DiscordError("cannot reach Discord: %s" % e)
        raise DiscordError("Discord kept rate limiting %s %s" % (method, path))

    def setup(self) -> dict:
        """Find the one server the bot is in and make sure the category and three channels exist."""
        me = self.call("GET", "/users/@me")
        guilds = self.call("GET", "/users/@me/guilds")
        if not guilds:
            raise DiscordError("the bot is not in any server yet (do the invite step)")
        if len(guilds) > 1:
            raise DiscordError("the bot is in %d servers; it must be in exactly one private server" % len(guilds))
        gid = guilds[0]["id"]
        chans = self.call("GET", "/guilds/%s/channels" % gid)
        cat = next((c for c in chans if c["type"] == 4 and c["name"] == CATEGORY), None)
        if cat is None:
            cat = self.call("POST", "/guilds/%s/channels" % gid, {"name": CATEGORY, "type": 4})
        ids = {}
        for key, name in CHANNELS.items():
            ch = next((c for c in chans if c["type"] == 0 and c["name"] == name), None)
            if ch is None:
                ch = self.call("POST", "/guilds/%s/channels" % gid,
                               {"name": name, "type": 0, "parent_id": cat["id"], "topic": TOPICS[key]})
            ids[key] = ch["id"]
        return {"bot": me.get("username"), "guild": guilds[0].get("name"), "guild_id": gid, "channels": ids}

    def post(self, channel_id: str, text: str) -> None:
        # allowed_mentions empty: a message can never ping anyone
        self.call("POST", "/channels/%s/messages" % channel_id, {"content": text[:1900], "allowed_mentions": {"parse": []}})


def usd(v) -> str:
    return "n/a" if v is None else "${:,.2f}".format(float(v))


def clock(ts: float) -> str:
    return time.strftime("%-I:%M %p", time.localtime(ts))


def render(e: dict) -> tuple[str, str] | None:
    """One event -> (channel key, message). None means the event is not posted (for example every minute tick)."""
    d = e.get("data") or {}
    k = e["kind"]
    if k == "window_open":
        return "windows", ":new: **Window to %s** opened. Kalshi line **%s**. YES wins if the 60-second average finishes at or above it." % (
            clock(d["close_ts"]), usd(d.get("strike")))
    if k == "window_settled":
        yes = d.get("result") == "yes"
        diff = None if d.get("final") is None or d.get("strike") is None else d["final"] - d["strike"]
        tail = "" if diff is None else " (%s%s vs the line)" % ("+" if diff >= 0 else "-", usd(abs(diff))[1:])
        note = "" if d.get("sources_agree") is not False else "  :warning: lab and bot disagree on this result"
        return "windows", "%s **Window to %s settled %s** at %s. Line was %s%s.%s" % (
            ":green_circle:" if yes else ":red_circle:", clock(d["close_ts"]), "YES" if yes else "NO", usd(d.get("final")),
            usd(d.get("strike")), tail, note)
    if k == "window_unsettled":
        return "health", ":grey_question: No result found for `%s` two hours after its close." % e.get("window")
    if k == "lab_decision":
        if d.get("action") in (None, "", "none"):
            return None
        strat = d.get("strategies")
        strat = ", ".join(strat) if isinstance(strat, list) else (strat or "")
        return "signals", ":mag: Lab at minute %s: **%s %s**%s%s. Paper only." % (
            d.get("minute"), d.get("action"), d.get("side") or "", (" (" + strat + ")") if strat else "",
            ("  blocked by: " + ", ".join(map(str, d["blocks"]))) if isinstance(d.get("blocks"), list) and d["blocks"] else "")
    if k == "feed_stale":
        return "health", ":red_square: **%s** feed stopped at %s. Reason: %s" % (d.get("feed"), clock(d.get("since") or e["ts"]), str(d.get("reason"))[:150])
    if k == "feed_recovered":
        return "health", ":green_square: **%s** feed is back after %s." % (d.get("feed"), _dur(d.get("down_s") or 0))
    return None


def _dur(s: float) -> str:
    s = int(s)
    return "%ds" % s if s < 90 else ("%d min" % round(s / 60) if s < 5400 else "%.1f hours" % (s / 3600))


class Feed:
    def __init__(self, paths: Paths, discord: Discord, state_file: str | None = None) -> None:
        self.paths = paths
        self.d = discord
        self.state_file = state_file or os.path.join(paths.data, "discord_state.json")
        self.state = {"last_seq": None, "posted": 0}
        try:
            with open(self.state_file, "r", encoding="utf-8") as fh:
                self.state.update(json.load(fh))
        except Exception:
            pass
        self.channels: dict = {}
        self.last_sig: dict = {}

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
        tmp = self.state_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.state, fh)
        os.replace(tmp, self.state_file)

    def new_events(self) -> list[dict]:
        if not os.path.exists(self.paths.team_db):
            return []
        c = sqlite3.connect("file:" + urllib.parse.quote(self.paths.team_db) + "?mode=ro", uri=True, timeout=2)
        c.row_factory = sqlite3.Row
        try:
            if self.state["last_seq"] is None:  # first ever run: start from now, do not replay history
                self.state["last_seq"] = c.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]
                self.save()
                return []
            rows = c.execute("SELECT * FROM events WHERE seq > ? AND kind != 'minute' AND mode = 'live' ORDER BY seq LIMIT 500",
                             (self.state["last_seq"],)).fetchall()
            top = c.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]
        finally:
            c.close()
        out = []
        for r in rows:
            e = dict(r)
            e["data"] = json.loads(e["data"])
            out.append(e)
        if not out and top > self.state["last_seq"]:  # only minute ticks arrived
            self.state["last_seq"] = top
            self.save()
        return out

    def step(self, now: float | None = None) -> int:
        now = time.time() if now is None else now
        evs = self.new_events()
        if not evs:
            return 0
        fresh = [e for e in evs if now - e["detected_ts"] <= MAX_AGE_S][-MAX_CATCH_UP:]
        skipped = len(evs) - len(fresh)
        n = 0
        if skipped > 0:
            self.d.post(self.channels["health"], ":fast_forward: Feed was offline. Skipped %d older updates; the dashboard has them." % skipped)
            self.state["last_seq"] = (fresh[0]["seq"] - 1) if fresh else evs[-1]["seq"]
            self.save()
        for e in fresh:
            r = render(e)
            if r is not None:
                key, text = r
                sig = (e.get("window"), text.split(":", 2)[-1]) if e["kind"] == "lab_decision" else None
                if sig is None or self.last_sig.get("lab") != (sig[0], (e["data"].get("action"), e["data"].get("side"))):
                    self.d.post(self.channels[key], text)
                    n += 1
                if sig is not None:
                    self.last_sig["lab"] = (sig[0], (e["data"].get("action"), e["data"].get("side")))
            self.state["last_seq"] = e["seq"]   # saved after each post, so a crash never repeats or loses one
            self.state["posted"] = self.state.get("posted", 0) + (1 if r is not None else 0)
            self.save()
        return n

    def run(self, every: float = 3.0, seconds: float | None = None) -> None:
        info = self.d.setup()
        self.channels = info["channels"]
        print("Discord feed: posting to server %r as %r. Ctrl-C to stop." % (info["guild"], info["bot"]), flush=True)
        if self.state["last_seq"] is None:
            self.d.post(self.channels["health"], ":wave: The BTC desk feed is connected. Window results, lab signals and data health will post here. Text only, no trading.")
        end = None if seconds is None else time.time() + seconds
        while end is None or time.time() < end:
            try:
                self.step()
            except DiscordError as e:
                print(time.strftime("%H:%M:%S"), "problem:", e, flush=True)
                time.sleep(15)
            time.sleep(every)


def main(argv=None) -> int:
    d = Paths()
    ap = argparse.ArgumentParser(description="Post data-feed events to a private Discord server (text only)")
    ap.add_argument("--data", default=d.data)
    ap.add_argument("--token-file", default=TOKEN_FILE)
    ap.add_argument("--check", action="store_true", help="check the token and server, create channels, post nothing")
    ap.add_argument("--seconds", type=float, default=None)
    a = ap.parse_args(argv)
    try:
        disc = Discord(read_token(a.token_file))
        if a.check:
            info = disc.setup()
            print("OK: bot %r is in server %r. Channels ready: %s" % (info["bot"], info["guild"], ", ".join(CHANNELS.values())))
            return 0
        Feed(Paths(data=a.data), disc).run(seconds=a.seconds)
    except DiscordError as e:
        print("Discord feed cannot start:", e, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
