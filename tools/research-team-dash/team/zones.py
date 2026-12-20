"""Supply and demand zones drawn by rule, to the owner's drawing and retirement rules of 19 Dec 2026.

Pure functions over candle lists ({"time", "open", "high", "low", "close"}, oldest first). No files, no network, no
clock: everything is computed from candles that had already closed at `as_of`, so nothing looks ahead.

The owner's rules, as coded:
- Timeframes: 15-minute zones are the primary structure; 5-minute zones are the refined ones nested inside them.
- Base candle: the last candle against the move before price left impulsively. "Impulsively" has no number in the
  owner's rules, so this file uses: within the next IMPULSE_CANDLES candles price travels at least IMPULSE_ATR times
  the average true range away from the base candle. That number is an assumption and is stored on every zone.
- Anchor: wick to body (demand: lowest wick tip up to the top of the body; supply: highest wick tip down to the
  bottom of the body). A small base candle (range under SMALL_ATR of the average range) uses its full range.
  The far wick is always included: it is the distal edge and the structural invalidation line.
- A zone dies when (1) a 5-minute or 15-minute candle BODY closes beyond the distal edge (a wick through it that
  closes back is a sweep, not a break), (2) it is tapped a third time, or (3) a refined zone goes
  DECAY_WINDOWS 15-minute windows without a reaction.

Not coded (left to the owner's judgement, and recorded as such): the body-to-body anchor for extreme news candles,
and clearing a zone because price reached the opposing 15-minute target and reversed structure.
"""
from __future__ import annotations

RULE_VERSION = "owner-2026-12-19.v1"
ATR_N = 14              # candles in the average true range
ATR_MIN = 10            # fewer real candles than this in the ATR span: the zone is not drawn
IMPULSE_ATR = 2.0       # assumption: the move away must be at least this many ATRs ...
IMPULSE_CANDLES = 3     # ... within this many candles after the base candle
SMALL_ATR = 0.5         # a base candle with a range under this many ATRs is anchored on its full range
WIDE_ATR = 3.0          # a base candle wider than this is flagged (the owner may prefer body-to-body by eye)
AWAY_FRAC = 0.0003      # a new tap needs price to first leave the near edge by max(zone height, 0.03% of price);
                        # the same rule as the chart (team/chart_zones.py), so both show one tap count per zone
MAX_LIVE_TAPS = 2       # taps 1 and 2 are live; the third tap kills the zone
DECAY_WINDOWS = 6       # refined zones: 15-minute windows without a reaction before the zone is cleared
REFINED_TFS = (60, 300)
BREAK_TFS = (300, 900)  # a body close beyond the distal edge counts on these candle sizes


def atr_at(cs: list, i: int, tf: int) -> float | None:
    """Average true range of the ATR_N candle slots before candle i. None when too many of them are missing."""
    t_i = cs[i]["time"]
    trs = []
    j = i - 1
    while j >= 0 and cs[j]["time"] >= t_i - ATR_N * tf:
        c = cs[j]
        prev_close = cs[j - 1]["close"] if j > 0 and cs[j - 1]["time"] == c["time"] - tf else None
        tr = c["high"] - c["low"]
        if prev_close is not None:
            tr = max(tr, abs(c["high"] - prev_close), abs(c["low"] - prev_close))
        trs.append(tr)
        j -= 1
    if len(trs) < ATR_MIN:
        return None
    a = sum(trs) / len(trs)
    return a if a > 0 else None


def detect(cs: list, tf: int) -> list:
    """Every zone the rule draws on these candles. A zone exists from `created_ts`, the close of the candle that
    completed the impulse; nothing before that moment may use it."""
    out, seen = [], set()
    for i in range(len(cs)):
        base = cs[i]
        a = atr_at(cs, i, tf)
        if a is None or base["close"] == base["open"]:
            continue
        side = "demand" if base["close"] < base["open"] else "supply"   # last candle AGAINST the move that follows
        done = None
        for k in range(1, IMPULSE_CANDLES + 1):
            if i + k >= len(cs) or cs[i + k]["time"] != base["time"] + k * tf:
                break   # a missing candle: the move cannot be judged, so no zone is drawn from this base
            c = cs[i + k]
            if side == "demand":
                if c["close"] < base["low"]:
                    break   # price closed under the base instead of leaving upward
                if c["high"] - base["high"] >= IMPULSE_ATR * a:
                    done = c
                    break
            else:
                if c["close"] > base["high"]:
                    break
                if base["low"] - c["low"] >= IMPULSE_ATR * a:
                    done = c
                    break
        if done is None:
            continue
        # "the LAST opposing candle before the impulse": skip this base if the next candle is also against the move
        nxt = cs[i + 1]
        if (side == "demand" and nxt["close"] < nxt["open"] and nxt is not done) or \
           (side == "supply" and nxt["close"] > nxt["open"] and nxt is not done):
            continue
        rng = base["high"] - base["low"]
        body_hi, body_lo = max(base["open"], base["close"]), min(base["open"], base["close"])
        if rng < SMALL_ATR * a:
            lo, hi, anchor = base["low"], base["high"], "full_range_small_candle"
        elif side == "demand":
            lo, hi, anchor = base["low"], body_hi, "wick_to_body"
        else:
            lo, hi, anchor = body_lo, base["high"], "wick_to_body"
        if hi <= lo:
            continue
        zid = "z:%d:%s:%d" % (tf, side, base["time"])
        if zid in seen:
            continue
        seen.add(zid)
        out.append({"id": zid, "side": side, "tf": tf, "low": lo, "high": hi,
                    "distal": lo if side == "demand" else hi, "proximal": hi if side == "demand" else lo,
                    "anchor": anchor, "wide": rng > WIDE_ATR * a, "base_ts": base["time"],
                    "created_ts": done["time"] + tf, "atr": a, "source": "rule", "rule_version": RULE_VERSION,
                    "impulse_atr": IMPULSE_ATR, "impulse_candles": IMPULSE_CANDLES})
    return out


def evolve(zone: dict, fine: list, breaks: dict, as_of: float, fine_tf: int = 60) -> dict:
    """The zone's state at `as_of`: taps so far, whether it is alive, and why not if it is dead.

    `fine` are the candles used to see taps (1-minute by default). `breaks` maps a candle size from BREAK_TFS to its
    candles, used for the body-close-through test. Only candles that had closed by `as_of` are read.
    """
    z = dict(zone)
    dem = z["side"] == "demand"
    z.update(taps=0, alive=True, dead_reason=None, dead_ts=None, last_touch_ts=None, tap_ts=[], in_zone_now=False,
             gap_s=0)
    events = []   # (ts, kind) in time order
    away = False
    inside = False
    prev_t = None
    for c in fine:
        end = c["time"] + fine_tf
        if end <= z["created_ts"] or end > as_of:
            continue
        if prev_t is not None and c["time"] - prev_t > fine_tf:
            z["gap_s"] += int(c["time"] - prev_t - fine_tf)   # unseen time: taps in it cannot be counted
        prev_t = c["time"]
        touching = (c["low"] <= z["proximal"]) if dem else (c["high"] >= z["proximal"])
        need = max(z["high"] - z["low"], AWAY_FRAC * z["proximal"])
        gone = (c["low"] - z["proximal"] >= need) if dem else (z["proximal"] - c["high"] >= need)
        if gone:
            away = True
        if touching:
            if away and not inside:
                events.append((end, "tap"))
            z["last_touch_ts"] = end
            away = False
            inside = True
        else:
            inside = False
        z["in_zone_now"] = touching
    for tf, cs in (breaks or {}).items():
        for c in cs:
            end = c["time"] + tf
            if end <= z["created_ts"] or end > as_of:
                continue
            if (c["close"] < z["distal"]) if dem else (c["close"] > z["distal"]):
                events.append((end, "break_%dm" % (tf // 60)))
                break
    events.sort()
    for ts, kind in events:
        if kind == "tap":
            z["taps"] += 1
            z["tap_ts"].append(ts)
            if z["taps"] > MAX_LIVE_TAPS:
                z.update(alive=False, dead_reason="third_tap", dead_ts=ts)
                break
        else:
            z.update(alive=False, dead_reason="body_close_through_" + kind[6:], dead_ts=ts)
            break
    if z["alive"] and z["tf"] in REFINED_TFS:
        ref = max(z["created_ts"], z["last_touch_ts"] or 0)
        if as_of - ref > DECAY_WINDOWS * 900:
            z.update(alive=False, dead_reason="untouched_%d_windows" % DECAY_WINDOWS, dead_ts=ref + DECAY_WINDOWS * 900)
    return z


def live_zones(c15: list, c5: list, c1: list, as_of: float) -> list:
    """All rule-drawn 15-minute and 5-minute zones with their state at `as_of`, alive or dead."""
    c15 = [c for c in c15 if c["time"] + 900 <= as_of]
    c5 = [c for c in c5 if c["time"] + 300 <= as_of]
    c1 = [c for c in c1 if c["time"] + 60 <= as_of]
    out = []
    for tf, cs in ((900, c15), (300, c5)):
        for z in detect(cs, tf):
            if z["created_ts"] > as_of:
                continue
            out.append(evolve(z, c1, {300: c5, 900: c15}, as_of))
    primaries = [z for z in out if z["tf"] == 900 and z["alive"]]
    for z in out:
        z["nested_in"] = None
        if z["tf"] == 300:
            for p in primaries:
                if p["side"] == z["side"] and z["low"] <= p["high"] and z["high"] >= p["low"]:
                    z["nested_in"] = p["id"]
                    break
    return out


def nearest(zs: list, price: float) -> dict:
    """The closest live supply zone at or above price and the closest live demand zone at or below it.

    A 15-minute zone is preferred as the level; a 5-minute zone nested in it is reported as the refined entry area.
    A zone price is sitting inside counts as nearest for its own side.
    """
    def pick(side: str):
        best = None
        for z in zs:
            if not z["alive"] or z["side"] != side:
                continue
            if side == "supply":
                if z["high"] < price:
                    continue
                d = max(0.0, z["low"] - price)
            else:
                if z["low"] > price:
                    continue
                d = max(0.0, price - z["high"])
            key = (d, 0 if z["tf"] == 900 else 1)
            if best is None or key < best[0]:
                best = (key, z)
        return best[1] if best else None
    return {"supply": pick("supply"), "demand": pick("demand")}
