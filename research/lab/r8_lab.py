"""Round two, idea R8a: the chart strategies of the owner's strategy lab, each one as a vote on the forecast.

    python -m research.lab.r8_lab votes    # the vote of every strategy for every older window, saved to r2/r8a/votes.npz
    python -m research.lab.r8_lab check    # proof that no candle closing after the decision changes a vote
    python -m research.lab.r8_lab table    # each strategy by itself: how often right, against what Kalshi's price already gave its side
    python -m research.lab.r8_lab test     # all votes as inputs of the forecast, scored once by round2.evaluate

A vote is +1 (up), -1 (down) or 0 (nothing), known 10 minutes before the close. The lab gave its signals at the close of a one-minute candle and
entered once a window on a signal inside it. So the vote is the strategy's LAST signal on a candle that closed from the window's opening second up to
the decision second. A candle closing on the opening second counts for the new window, as in the lab. "trend_state" and "follow_trend" are not signals
but states: how the trend stood at the decision second.

Settings are the lab's defaults, none was tried or changed here. Prices are Binance's one-minute candles of BTCUSDT from Jan 1 2026 (the lab used
Coinbase's). Three of the lab's helper files are lost. What they did is written again from how the lab used them, marked "rebuilt" below.
Checked before any result was read, on Jul 2025 to Jun 2026: the rebuilt strategies speak about as often as the lab wrote down (0.9 to 1.4 times).
The three oldest ones had their numbers in a lost file. A rebuild had to speak between half and twice as often as the lab's to stay: Siren Song (0.51)
and Church Bell (0.53) stay as rough copies, Morning Chime (2.05) is left out.
"""

from __future__ import annotations

import json
import sys
from functools import cache, cached_property
from multiprocessing import Pool

import numpy as np
import pandas as pd

from . import data, stats
from .paths import DATA, PRIMARY, SPLIT
from .walk import FOLDS, month

DIR = DATA / "r2/r8a"
FIRST = month(1)  # Jan 1 2026: the slowest averages have settled by the first window, Mar 18
CANDLES_FROM = month(1, 2021)
ROW = 10.0  # dollars per step of the volume profile (rebuilt: the lab's step is not known)


@cache
def candles() -> dict[str, np.ndarray]:
    """One-minute candles, `t` is the second a candle opens. Missing minutes are left out, as in the lab."""
    with np.load(DATA / "r2/r4/candles.npz") as z:
        a = (FIRST - CANDLES_FROM) // 60
        d = {k: z[f"spot_BTC.{k}"][a:] for k in ("o", "h", "l", "c", "v")}
        ok = ~z["spot_BTC.gap"][a:]
    t = FIRST + 60 * np.arange(len(ok))
    assert t[-1] + 60 == SPLIT  # nothing later is ever read
    return {k: x[ok] for k, x in (d | dict(t=t)).items()}


# ---------------------------------------------------------------- small tools


def before(x: np.ndarray, k: int = 1, fill: float = 0) -> np.ndarray:
    return np.r_[np.full(k, fill), x[:-k]]


def ema(x: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(x).ewm(span=n, adjust=False).mean().to_numpy()


def wilder(x: np.ndarray, n: int = 14) -> np.ndarray:
    return pd.Series(x).ewm(alpha=1 / n, adjust=False).mean().to_numpy()


def sides(up: np.ndarray, down: np.ndarray) -> np.ndarray:
    return np.where(up, 1, np.where(down, -1, 0)).astype(np.int8)


def starts(d: np.ndarray) -> np.ndarray:
    """Only the candle on which a state turns on."""
    return np.where(before(d) == d, 0, d).astype(np.int8)


def average_range(h: np.ndarray, low: np.ndarray) -> np.ndarray:
    """Rebuilt: mean of high minus low over the last 14 candles."""
    return pd.Series(h - low).rolling(14, min_periods=1).mean().to_numpy()


def day_vwap(t: np.ndarray, h: np.ndarray, low: np.ndarray, c: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Rebuilt: average price paid since midnight UTC, each candle at (high + low + close) / 3."""
    p, day = (h + low + c) / 3, t // 86400
    s = pd.DataFrame(dict(a=p * v, b=v)).groupby(day).cumsum()
    with np.errstate(invalid="ignore", divide="ignore"):
        return (s["a"] / s["b"]).to_numpy()


def profile(h: np.ndarray, low: np.ndarray, v: np.ndarray, row: float = ROW) -> tuple[float, float, float]:
    """Rebuilt: a candle's volume is spread evenly over its range. Returns the price with the most volume (POC) and the edges (VAH, VAL) of the
    band around it that holds 70% of the volume, grown one step at a time to the side with more volume."""
    edge = row * np.arange(np.floor(low.min() / row), np.floor(h.max() / row) + 2)
    below = (v * np.clip((edge[:, None] - low) / np.maximum(h - low, 1e-9), 0, 1)).sum(1)
    q = np.diff(below)
    a = b = int(q.argmax())
    while q[a : b + 1].sum() < 0.7 * q.sum():
        under, over = q[a - 1] if a else -1.0, q[b + 1] if b + 1 < len(q) else -1.0
        a, b = (a, b + 1) if over >= under else (a - 1, b)
    return float(edge[q.argmax()] + row / 2), float(edge[b + 1]), float(edge[a])


def yesterday(t: np.ndarray, h: np.ndarray, low: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Rebuilt: POC, VAH and VAL of the UTC day before, for every candle. Unknown when that day has fewer than 1,000 minutes."""
    day = t // 86400
    out = np.full((3, len(t)), np.nan)
    u, a, n = np.unique(day, return_index=True, return_counts=True)
    for k in range(1, len(u)):
        if u[k] == u[k - 1] + 1 and n[k - 1] >= 1000:
            q = slice(a[k - 1], a[k])
            out[:, a[k] : a[k] + n[k]] = np.array(profile(h[q], low[q], v[q]))[:, None]
    return out


# ---------------------------------------------------------------- everything the strategies read


class Frame:
    """One row per closed one-minute candle. A longer candle belongs to the row on which it closes."""

    def __init__(self, d: dict[str, np.ndarray]) -> None:
        self.t, self.o, self.h, self.l, self.c, self.v = (d[k] for k in ("t", "o", "h", "l", "c", "v"))
        self.n, self.kept = len(self.t), {}
        lc = np.log(self.c)
        r = pd.Series(np.where(np.r_[False, np.diff(self.t) == 60], np.r_[np.nan, np.diff(lc)], np.nan))
        ew = np.sqrt((r**2).ewm(alpha=0.06, adjust=False, ignore_na=True).mean())
        s = np.sqrt((ew**2 + r.rolling(60, min_periods=20).std().fillna(ew) ** 2) / 2).clip(lower=1e-5).bfill().fillna(1e-3)
        self.vol = (s / s.rolling(1440, min_periods=240).median().fillna(s.expanding().median())).to_numpy()
        self.sigma = s.to_numpy()
        self.move1 = np.nan_to_num(r.to_numpy() / self.sigma)
        self.move5, self.move15, self.move30 = (np.nan_to_num((lc - before(lc, w, np.nan)) / (self.sigma * np.sqrt(w))) for w in (5, 15, 30))
        path = pd.Series(self.c).diff().abs().rolling(30).sum().to_numpy()
        with np.errstate(invalid="ignore", divide="ignore"):
            self.oneway = np.nan_to_num(np.abs(self.c - before(self.c, 30, np.nan)) / path)
        self.follow = sides((self.oneway >= 0.35) & (self.move30 >= 1), (self.oneway >= 0.35) & (self.move30 <= -1))
        self.vwap = day_vwap(self.t, self.h, self.l, self.c, self.v)

    def bars(self, m: int) -> dict[str, np.ndarray]:
        """Candles of `m` minutes that have closed. One that misses more than a fifth of its minutes is dropped."""
        if m not in self.kept:
            u, a, n = np.unique(self.t // (60 * m), return_index=True, return_counts=True)
            z, end = a + n - 1, u * 60 * m + 60 * (m - 1)
            ok = (n >= 0.8 * m) & (end <= self.t[-1])
            b = dict(t=u * 60 * m, o=self.o[a], h=np.maximum.reduceat(self.h, a), l=np.minimum.reduceat(self.l, a), c=self.c[z], v=np.add.reduceat(self.v, a))
            b["row"] = np.where(self.t[z] == end, z, -1)
            b = {k: x[ok] for k, x in b.items()}
            b["range"] = average_range(b["h"], b["l"])
            v = pd.Series(b["v"])
            with np.errstate(invalid="ignore", divide="ignore"):
                b["volume"] = (v / v.shift(1).rolling(12, min_periods=6).mean()).to_numpy()  # against the 12 candles before
            pc = before(b["c"], 1, np.nan)
            b["true"] = np.fmax(np.fmax(b["h"] - b["l"], np.abs(b["h"] - pc)), np.abs(b["l"] - pc))
            self.kept[m] = b
        return self.kept[m]

    def rows(self, b: dict, d: np.ndarray) -> np.ndarray:
        """Signals of longer candles, put on the rows where those candles closed."""
        out, i = np.zeros(self.n, np.int8), np.flatnonzero((d != 0) & (b["row"] >= 0))
        out[b["row"][i]] = d[i]
        return out

    def held(self, b: dict, x: np.ndarray, start: float = 0) -> np.ndarray:
        """The value of the last closed longer candle, for every row."""
        k = np.searchsorted(b["row"][b["row"] >= 0], np.arange(self.n), "right") - 1
        return np.where(k >= 0, x[b["row"] >= 0][np.maximum(k, 0)], start)

    @cached_property
    def prior(self) -> np.ndarray:
        return yesterday(self.t, self.h, self.l, self.v)

    # ------------------------------------------------------------ swings, sweeps, breaks, gaps, all on 5-minute candles

    @cached_property
    def swings(self) -> tuple[np.ndarray, np.ndarray]:
        """Rebuilt: a high above (a low below) the three candles on each side of it. It is known when the third candle after it has closed."""
        b, out = self.bars(5), []
        for x in (b["h"], -b["l"]):
            q = np.ones(len(x), bool)
            q[:3] = q[-3:] = False
            for j in (1, 2, 3):
                q[j:] &= x[j:] > x[:-j]
                q[:-j] &= x[:-j] > x[j:]
            out.append(q)
        return out[0], out[1]

    @cached_property
    def sweeps(self) -> list[tuple[int, int]]:
        """Rebuilt: a candle that trades past a swing no candle has passed yet (at most 96 candles old) and closes back inside.
        Candle and direction of the reversal."""
        b, out = self.bars(5), []
        for x, c, swing, d in ((b["h"], b["c"], self.swings[0], -1), (-b["l"], -b["c"], self.swings[1], 1)):
            fresh: list[int] = []
            for i in range(4, len(x)):
                if swing[i - 4]:
                    fresh.append(i - 4)
                fresh = [s for s in fresh if i - s <= 96]
                if fresh and x[i] > min(x[s] for s in fresh):
                    if any(c[i] < x[s] < x[i] for s in fresh):
                        out.append((i, d))
                    fresh = [s for s in fresh if x[s] >= x[i]]
        return sorted(out)

    @cached_property
    def breaks(self) -> list[tuple[int, int, bool, float, int]]:
        """Rebuilt: a close beyond the latest known swing; each swing breaks once. Candle, direction, whether it goes on in the direction of the
        break before it (BOS) or turns (CHoCH), level, and candle of the swing."""
        b, out, last = self.bars(5), [], 0
        h, low, c, (tops, lows) = b["h"], b["l"], b["c"], self.swings
        top = bottom = -1
        for i in range(4, len(c)):
            top, bottom = i - 4 if tops[i - 4] else top, i - 4 if lows[i - 4] else bottom
            if top >= 0 and c[i] > h[top]:
                out.append((i, 1, last >= 0, h[top], top))
                top, last = -1, 1
            elif bottom >= 0 and c[i] < low[bottom]:
                out.append((i, -1, last <= 0, low[bottom], bottom))
                bottom, last = -1, -1
        return out

    @cached_property
    def gaps(self) -> list[tuple[int, int, int]]:
        """Fair value gaps that were entered and rejected within 36 candles: candle of the rejection, direction, candle that made the gap."""
        b, out = self.bars(5), []
        o, h, low, c, n = b["o"], b["h"], b["l"], b["c"], len(b["c"])
        near = np.r_[False, False, b["t"][2:] - b["t"][:-2] == 600]
        for i in np.flatnonzero(near):
            for d, a, z in ((1, h[i - 2], low[i]), (-1, h[i], low[i - 2])):
                if not (z > a and z - a >= 0.25 * b["range"][i]):
                    continue
                touch = n
                for j in range(i + 1, min(n, i + 37)):
                    if (c[j] < a if d == 1 else c[j] > z) or j > touch + 1:
                        break
                    inside = low[j] <= z if d == 1 else h[j] >= a
                    touch = min(touch, j) if inside else touch
                    if inside and (c[j] >= (a + z) / 2 and c[j] > o[j] if d == 1 else c[j] <= (a + z) / 2 and c[j] < o[j]):
                        out.append((j, d, i))
                        break
        return out

    @cached_property
    def trend_state(self) -> np.ndarray:
        """15-minute averages stacked 9 > 21 > 50, the last 30 minutes mostly one way, the hour's close above its average of 9."""
        b = self.bars(15)
        e9, e21, e50 = (ema(b["c"], n) for n in (9, 21, 50))
        a = self.held(b, sides((e9 > e21) & (e21 > e50), (e9 < e21) & (e21 < e50)))
        way = np.where(self.move30 > 0, self.oneway, -self.oneway)
        return sides((a == 1) & (self.hour == 1) & (way >= 0.35), (a == -1) & (self.hour == -1) & (way <= -0.35))

    @cached_property
    def hour(self) -> np.ndarray:
        b = self.bars(60)
        return self.held(b, np.sign(b["c"] - ema(b["c"], 9)))


# ---------------------------------------------------------------- the strategies: one signal (+1, -1, 0) for every row


def liquidity_sweep(F: Frame) -> np.ndarray:
    """A sweep, and the next candle closes past its middle in the new direction without a new extreme."""
    b = F.bars(5)
    o, h, low, c, d = b["o"], b["h"], b["l"], b["c"], np.zeros(len(b["c"]), int)
    for i, s in F.sweeps:
        j, mid = i + 1, (h[i] + low[i]) / 2
        if j < len(c) and (c[j] > mid and c[j] > o[j] and low[j] >= low[i] if s == 1 else c[j] < mid and c[j] < o[j] and h[j] <= h[i]):
            d[j] = s
    return F.rows(b, d)


def fvg(F: Frame) -> np.ndarray:
    d = np.zeros(len(F.bars(5)["c"]), int)
    for j, s, _ in F.gaps:
        d[j] = s
    return F.rows(F.bars(5), d)


def order_block(F: Frame) -> np.ndarray:
    """The last candle of the other color before the move that broke structure; the first return into it that closes back out."""
    b, seen = F.bars(5), set()
    o, h, low, c, n = b["o"], b["h"], b["l"], b["c"], len(b["c"])
    d = np.zeros(n, int)
    for i, s, _, _, swing in F.breaks:
        origin = swing + int(low[swing : i + 1].argmin() if s == 1 else h[swing : i + 1].argmax())
        zone = next((j for j in range(i - 1, origin - 1, -1) if (c[j] < o[j] if s == 1 else c[j] > o[j])), None)
        if zone is None or (zone, s) in seen:
            continue
        seen.add((zone, s))
        a, z, touch = low[zone], h[zone], n
        for m in range(i + 1, min(n, i + 49)):
            if (c[m] < a if s == 1 else c[m] > z) or m > touch + 1:
                break
            inside = low[m] <= z if s == 1 else h[m] >= a
            touch = min(touch, m) if inside else touch
            if inside and (c[m] > z and c[m] > o[m] if s == 1 else c[m] < a and c[m] < o[m]):
                d[m] = s
                break
    return F.rows(b, d)


def broken(F: Frame, kind: bool | None, beyond: float = 0.0, volume: float = 0.0) -> np.ndarray:
    b = F.bars(5)
    d = np.zeros(len(b["c"]), int)
    for i, s, on, level, _ in F.breaks:
        if (kind is None or on == kind) and (b["c"][i] - level) * s >= beyond * b["range"][i] and (not volume or b["volume"][i] >= volume):
            d[i] = s
    return F.rows(b, d)


def heavy_volume(F: Frame) -> np.ndarray:
    """Twice the usual volume, a body of 60% of the range or more, the close in the outer quarter."""
    b = F.bars(5)
    r = np.maximum(b["h"] - b["l"], 1e-9)
    big, place = (b["volume"] >= 2) & (np.abs(b["c"] - b["o"]) / r >= 0.6), (b["c"] - b["l"]) / r
    return F.rows(b, sides(big & (place >= 0.75) & (b["c"] > b["o"]), big & (place <= 0.25) & (b["c"] < b["o"])))


def vwap(F: Frame) -> np.ndarray:
    """Two closes in a row on the other side of the day's average price."""
    b = F.bars(5)
    s = np.nan_to_num(np.sign(b["c"] - np.where(b["row"] >= 0, F.vwap[b["row"]], np.nan)))
    return F.rows(b, np.where((s == before(s)) & (before(s, 2) == -s), s, 0))


def value_area(F: Frame) -> np.ndarray:
    """A candle that passes the edge of yesterday's value area from inside and closes back inside: toward the POC."""
    b = F.bars(5)
    poc, top, bottom = np.where(b["row"] >= 0, F.prior[:, b["row"]], np.nan)
    c, was = b["c"], np.r_[True, ((b["c"] <= top) & (b["c"] >= bottom))[:-1]]
    return F.rows(b, sides((b["l"] < bottom) & (c >= bottom) & was & (c < poc) & ~((b["h"] > top) & (c <= top) & (c > poc)), (b["h"] > top) & (c <= top) & was & (c > poc)))


def momentum(F: Frame) -> np.ndarray:
    return starts(sides((F.move15 >= 1.5) & (F.move5 >= 0.3), (F.move15 <= -1.5) & (F.move5 <= -0.3)))


def channel(b: dict[str, np.ndarray]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A close above the highest high or below the lowest low of the 20 candles before it."""
    hi, lo = pd.Series(b["h"]).shift(1).rolling(20).max().to_numpy(), pd.Series(b["l"]).shift(1).rolling(20).min().to_numpy()
    return sides(b["c"] > hi, b["c"] < lo), hi, lo


def donchian(F: Frame) -> np.ndarray:
    """The breakout on 15-minute candles, with 1.5 times the usual volume."""
    b = F.bars(15)
    return F.rows(b, np.where(np.nan_to_num(b["volume"]) >= 1.5, channel(b)[0], 0))


def stretched(F: Frame) -> np.ndarray:
    """Two standard deviations from the average of 20 candles while there is no trend (ADX under 25): back toward the average."""
    b = F.bars(5)
    s = pd.Series(b["c"])
    with np.errstate(invalid="ignore", divide="ignore"):
        z = np.nan_to_num(((s - s.rolling(20).mean()) / s.rolling(20).std()).to_numpy())
        up, down, atr = np.r_[0, np.diff(b["h"])], np.r_[0, -np.diff(b["l"])], wilder(b["true"])
        p, m = (100 * wilder(np.where((x > y) & (x > 0), x, 0.0)) / atr for x, y in ((up, down), (down, up)))
        calm = np.nan_to_num(wilder(np.nan_to_num(100 * np.abs(p - m) / (p + m)))) < 25
    return starts(sides((z <= -2) & calm, (z >= 2) & calm))


def atr_regime(F: Frame) -> np.ndarray:
    """High volatility against its day: the 20-candle breakout. Low: the stretched price back to its average."""
    b = F.bars(5)
    a = pd.Series(wilder(b["true"]))
    r = np.nan_to_num((a / a.rolling(288, min_periods=48).median()).to_numpy(), nan=1.0)
    return F.rows(b, np.where(r >= 1.2, channel(b)[0], np.where(r <= 0.9, stretched(F), 0)))


def spike(F: Frame) -> np.ndarray:
    """One minute of three times the normal size or more: against it."""
    return sides(F.move1 <= -3, F.move1 >= 3)


def sweep_then_gap(F: Frame, with_break: bool = False) -> np.ndarray:
    """A rejected gap whose direction was swept at most 12 candles earlier, before the gap was made."""
    b = F.bars(5)
    d, last, broke = np.zeros(len(b["c"]), int), {}, {}
    for s in (1, -1):
        last[s], broke[s] = np.full(len(d), -(10**9)), np.full(len(d), -(10**9))
        last[s][[i for i, x in F.sweeps if x == s]] = [i for i, x in F.sweeps if x == s]
        broke[s][[x[0] for x in F.breaks if x[1] == s]] = [x[0] for x in F.breaks if x[1] == s]
        last[s], broke[s] = np.maximum.accumulate(last[s]), np.maximum.accumulate(broke[s])
    for j, s, made in F.gaps:
        if j - last[s][j] <= 12 and last[s][j] <= made and (not with_break or last[s][j] < broke[s][j - 1]):
            d[j] = s
    return F.rows(b, d)


def breakout_retest(F: Frame) -> np.ndarray:
    """A 20-candle breakout that comes back to the level within 6 candles and closes on the right side of it."""
    b = F.bars(5)
    (s, hi, lo), d = channel(b), np.zeros(len(b["c"]), int)
    for i in np.flatnonzero(s):
        level = hi[i] if s[i] == 1 else lo[i]
        for j in range(i + 1, min(len(d), i + 7)):
            if b["c"][j] < level if s[i] == 1 else b["c"][j] > level:
                break
            if b["l"][j] <= level + 0.1 * b["range"][j] if s[i] == 1 else b["h"][j] >= level - 0.1 * b["range"][j]:
                d[j] = s[i]
                break
    return F.rows(b, d)


def church_bell(F: Frame) -> np.ndarray:
    """Up only. The rule is the lab's; its numbers were in a lost file. Rebuilt with the lab's own: a 15-minute move of 1.5 and a 5-minute move of 0.3
    times normal, volume 1.2 times normal, volatility below its "high" line of 1.6, the last two swing highs and lows rising, the hour not down."""
    b = F.bars(5)
    e9, e21, e50 = (ema(b["c"], n) for n in (9, 21, 50))
    rising = np.ones(len(b["c"]), bool)
    for x, q in zip((b["h"], b["l"]), F.swings, strict=True):
        i = np.flatnonzero(q)
        k = np.searchsorted(i + 3, np.arange(len(x)), "right")  # swings known when a candle has closed
        rising &= (k >= 2) & (x[i][np.maximum(k - 1, 0)] > x[i][np.maximum(k - 2, 0)])
    ok = F.held(b, (e9 > e21) & (e21 > e50) & rising & ~(b["volume"] < 1.2)) == 1
    return (ok & (F.move15 >= 1.5) & (F.move5 >= 0.3) & (F.hour != -1) & (F.vol < 1.6)).astype(np.int8)


def signals(F: Frame) -> dict[str, np.ndarray]:
    value, speed = value_area(F), momentum(F)
    side = np.nan_to_num(np.sign(F.c - F.vwap))
    return dict(
        liquidity_sweep=liquidity_sweep(F),
        fvg=fvg(F),
        order_block=order_block(F),
        bos=broken(F, True),
        choch=broken(F, False),
        volume=heavy_volume(F),
        vwap=vwap(F),
        value_area=value,
        momentum=speed,
        trend=starts(F.trend_state),
        donchian=donchian(F),
        zscore_mr=F.rows(F.bars(5), stretched(F)),
        atr_regime=atr_regime(F),
        spike=spike(F),
        sweep_fvg=sweep_then_gap(F),
        structure_volume=broken(F, None, 0.25, 1.5),
        va_vwap=np.where(side == value, value, 0),
        momentum_trend=np.where(F.trend_state == speed, speed, 0),
        breakout_retest=breakout_retest(F),
        siren_song=np.minimum(sweep_then_gap(F, with_break=True), 0),  # down only: a swept high, a break down after it, a rejected gap (rebuilt)
        church_bell=church_bell(F),
    )


# ---------------------------------------------------------------- votes


def votes(d: dict[str, np.ndarray], T: np.ndarray) -> tuple[list[str], np.ndarray]:
    """For every decision second: the last signal on a candle that closed from the opening (T - 300) up to T, and the two states at T."""
    F = Frame(d)
    S = signals(F)
    closed, V = F.t + 60, np.zeros((len(T), len(S) + 2), np.int8)
    for back in range(0, 301, 60):
        r = np.minimum(np.searchsorted(closed, T - back), F.n - 1)
        there = closed[r] == T - back
        for j, s in enumerate(S.values()):
            V[:, j] = np.where((V[:, j] == 0) & there, s[r], V[:, j])
    r = np.searchsorted(closed, T, "right") - 1
    V[:, -2], V[:, -1] = F.trend_state[r], F.follow[r]
    return [*S, "trend_state", "follow_trend"], V


def write() -> None:
    d = data.load(PRIMARY)
    assert (d["T"] == d["close"] - 600).all()
    names, V = votes(candles(), d["T"].astype(np.int64))
    DIR.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(DIR / "votes.npz", tick=d["tick"], names=np.array(names), V=V)
    print(len(V), "windows")
    for j, n in enumerate(names):
        print(f"{n:18s} up {int((V[:, j] == 1).sum()):5d} down {int((V[:, j] == -1).sum()):5d}")


def read() -> tuple[dict, list[str], np.ndarray]:
    d, z = data.load(PRIMARY), np.load(DIR / "votes.npz")
    assert np.array_equal(d["tick"], z["tick"])
    return d, [str(n) for n in z["names"]], z["V"]


def one(job: tuple[int, int, bytes]) -> tuple[bool, bool, bool]:
    """All candles closing after T replaced by invented ones, everything computed again; and once more with those candles cut away.
    The last answer is the test of the test: candles up to T changed as well must move some vote."""
    T, seed, saved = job
    c, g = candles(), np.random.default_rng(seed)
    late = c["t"] + 60 > T
    x = {k: v.copy() for k, v in c.items()}
    n, w = int(late.sum()), np.array([T])
    p = c["c"][~late][-1] * g.uniform(0.7, 1.4) * np.exp(np.cumsum(g.normal(0, 0.002, n + 1)))
    x["o"][late], x["c"][late], x["v"][late] = p[:-1], p[1:], g.gamma(2.0, 20.0, n)
    x["h"][late], x["l"][late] = (f(p[:-1], p[1:]) * (1 + s * g.uniform(0, 0.002, n)) for f, s in ((np.maximum, 1), (np.minimum, -1)))
    a, b = votes(x, w)[1][0], votes({k: v[~late] for k, v in c.items()}, w)[1][0]
    early = {k: v[~late].copy() for k, v in c.items()}
    for k in ("o", "h", "l", "c"):
        early[k][-300:] = early[k][-300:][::-1]
    e = votes(early, w)[1][0]
    return a.tobytes() == saved, b.tobytes() == saved, e.tobytes() == saved


def check(windows: int = 300) -> None:
    d, _, V = read()
    i = np.random.default_rng(20261231).choice(len(V), windows, replace=False)
    with Pool(2) as p:
        R = np.array(p.map(one, [(int(d["T"][k]), int(k), V[k].tobytes()) for k in i], chunksize=5))
    print(f"{windows} windows, {V.shape[1]} votes each: unchanged with invented candles after T {R[:, 0].sum()}, with none after T {R[:, 1].sum()}; "
          f"test of the test, last 300 candles before T turned around: unchanged {R[:, 2].sum()}")  # fmt: skip
    assert R[:, :2].all() and not R[:, 2].all()


def survive(p: np.ndarray, level: float = 0.05) -> np.ndarray:
    """Benjamini and Hochberg: the largest set of finds of which at most `level` is expected to be luck."""
    o = np.argsort(p)
    k = np.flatnonzero(p[o] <= level * np.arange(1, len(p) + 1) / len(p))
    out = np.zeros(len(p), bool)
    out[o[: k[-1] + 1 if len(k) else 0]] = True
    return out


def table() -> None:
    d, names, V = read()
    q = d["T"] >= FOLDS[0][0]
    y, mid, T, V = d["y"][q], d["mid"][q], d["T"][q], V[q]
    w, first = stats.Days(T), T < month(7)
    R = []
    for j, n in enumerate(names):
        v = V[:, j]
        s = (v != 0).astype(float)
        right, price = s * np.where(v == 1, y, 1 - y), s * np.where(v == 1, mid, 1 - mid)
        cut = lambda x, k: 100 * float(x[k].sum() / max(s[k].sum(), 1))  # noqa: E731
        x, days = right - price, w.sums(s)
        b = w.sums(x)[days > 0] / days[days > 0]
        R.append(
            dict(
                name=n, n=int(s.sum()), right=cut(right, s > 0), price=cut(price, s > 0), diff=cut(x, s > 0),
                lo=100 * stats.rng(b)[0], hi=100 * stats.rng(b)[1], half1=cut(x, first), half2=cut(x, ~first),
                n1=int(s[first].sum()), n2=int(s[~first].sum()), p=float(min(1.0, 2 * (1 + min((b <= 0).sum(), (b >= 0).sum())) / (1 + len(b)))),
            )
        )  # fmt: skip
    for r, k in zip(R, survive(np.array([r["p"] for r in R])), strict=True):
        r["survives"] = bool(k)
    R.sort(key=lambda r: -r["diff"])
    (DIR / "table.json").write_text(json.dumps(dict(windows=len(y), days=len(w.u), rows=R), indent=1) + "\n")
    print(f"{len(y)} windows, {len(w.u)} days. Right and price in 100, difference in points, 95% range by whole days")
    for r in R:
        print(f"{r['name']:18s} {r['n']:5d} right {r['right']:6.2f} price {r['price']:6.2f} diff {r['diff']:+6.2f} ({r['lo']:+6.2f} to {r['hi']:+6.2f}) "
              f"May-Jun {r['half1']:+6.2f} Jul-Aug {r['half2']:+6.2f} p {r['p']:.4f} {'survives' if r['survives'] else ''}")  # fmt: skip


def test() -> None:
    from .round2 import evaluate

    d, names, V = read()
    r = evaluate("R8a", d["tick"], V.astype(float), ["vote_" + n for n in names], threads=2, note="Chart strategies of the lab, one vote each")
    print(json.dumps({k: v for k, v in r.items() if k != "inputs"}, indent=1))


if __name__ == "__main__":
    {"votes": write, "check": check, "table": table, "test": test}[sys.argv[1]]()
