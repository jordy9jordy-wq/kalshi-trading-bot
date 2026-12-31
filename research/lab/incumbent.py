"""Replay of the current bot's forecast (HeuristicModel "heuristic_v2" fed by FeatureEngine).

Same arithmetic as src/features/indicators.py, src/features/feature_engine.py and src/model/predict.py,
written for speed. tests/test_research_lab.py compares it with the bot's own code (made-up prices) to 0.0001. On real trades it can
differ in a few windows of a thousand: the bot keeps old indicator values when the last price and the number of prices did not change.
Inputs the public record does not hold (Kalshi depth, Kraken, Chainlink, liquidations) are passed as zeros
unless the caller has them.
"""

from __future__ import annotations

import math

import numpy as np
from numba import njit

SIG = [
    "momentum",
    "technical",
    "orderflow",
    "mean_reversion",
    "cross_exchange",
    "taker_flow",
    "settlement_bias",
    "cross_asset",
    "chainlink",
    "btc_beta",
    "hour_signal",
    "funding_rate",
    "predicted_funding",
    "liquidation",
    "funding_divergence",
    "liquidation_ratio",
    "path_efficiency",
    "time_decay",
]
W = np.array(
    [0.38, 0.18, 0.02, 0.10, 0.07, 0.01, 0.0, 0.03, 0.02, 0.06, 0.005, 0.01, 0.005, 0.005, 0.01, 0.005, 0.02, 0.10]
)


@njit(cache=True)
def _mom(p, n0, n, ticks):
    m = n - n0
    if m < 2:
        return 0.0
    w = min(max(1, ticks), m)
    s = p[n - w]
    return 0.0 if s == 0 else (p[n - 1] - s) / s


@njit(cache=True)
def _pe(p, n0, n, w):
    a = max(n0, n - w)
    if n - a < 2:
        return 0.0
    t = 0.0
    for i in range(a + 1, n):
        t += abs(p[i] - p[i - 1])
    return 0.0 if t == 0 else abs(p[n - 1] - p[a]) / t


@njit(cache=True)
def _macd(p, n0, n):
    if n - n0 < 175:
        return 0.0
    af, as_, ag = 2 / 61.0, 2 / 131.0, 2 / 46.0
    f = s = p[n0]
    g = 0.0
    for i in range(n0 + 1, n):
        f = af * p[i] + (1 - af) * f
        s = as_ * p[i] + (1 - as_) * s
        m = f - s
        g = ag * m + (1 - ag) * g
    return (f - s) - g


@njit(cache=True)
def _sum20(x):
    """Adds 20 numbers in the order numpy does. On 20 equal prices the rounding decides whether the band is zero wide, so the order counts."""
    r = np.empty(8)
    for i in range(8):
        r[i] = x[i] + x[i + 8]
    t = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]))
    for i in range(16, 20):
        t += x[i]
    return t


@njit(cache=True)
def tick_features(p, v, i30, i15, i1, n):
    """p, v: tick prices and sizes; ticks [i30,n) are the last 30 min, [i15,n) the last 15, [i1,n) the last minute.
    -> 15s,60s,180s,600s,1800s momentum, vol, rsi, bollinger, macd hist, roc accel, vol-weighted momentum, path 60/180/300"""
    o = np.zeros(14)
    n0 = i15
    for k, s in enumerate((15, 60, 180, 600)):
        o[k] = _mom(p, n0, n, 2 * s)
    o[4] = _mom(p, i30, n, 3600)
    m = n - n0
    if m >= 2:
        a = max(n0, n - 300)
        L = n - a - 1
        if L > 0:
            x = np.empty(L)
            for i in range(L):
                x[i] = math.log(p[a + i + 1]) - math.log(p[a + i])
            o[5] = x.std()
    per = min(14, max(2, m - 1))
    o[6] = 50.0
    if m >= per + 1:
        g = l = 0.0
        for i in range(n - per, n):
            d = p[i] - p[i - 1]
            if d > 0:
                g += d
            else:
                l -= d
        g /= per
        l /= per
        o[6] = (100.0 if g > 0 else 50.0) if l == 0 else 100.0 - 100.0 / (1.0 + g / l)
    if m >= 20:
        y = p[n - 20 : n]
        c = _sum20(y) / 20
        s = math.sqrt(_sum20((y - c) * (y - c)) / 20)
        if s > 0:
            o[7] = max(-1.0, min(1.0, (p[n - 1] - c) / (2 * s)))
    o[8] = _macd(p, n0, n)
    if m >= 61:
        c, mi, pr = p[n - 1], p[n - 31], p[n - 61]
        o[9] = ((c - mi) / mi - (mi - pr) / pr) / 30
    a = max(i1, n - 60)
    if n - i1 >= 2 and n - a >= 2:
        num = den = 0.0
        for i in range(a + 1, n):
            num += (p[i] - p[i - 1]) / p[i - 1] * v[i]
            den += v[i]
        if den > 0:
            o[10] = num / den
    for k, s in enumerate((60, 180, 300)):
        o[11 + k] = _pe(p, n0, n, 2 * s)
    return o


@njit(cache=True)
def signals(f, time_norm, hour, ex, w):
    """f = tick_features; ex = the ten outside signals in SIG order (orderflow, cross_exchange, taker, settlement, cross_asset,
    chainlink, btc_beta, funding, predicted_funding, liquidation, funding_div, liq_ratio). -> 18 signals, consistency"""
    s = np.zeros(18)
    mom = (
        0.05 * math.tanh(f[0] / 0.005)
        + 0.10 * math.tanh(f[1] / 0.005)
        + 0.20 * math.tanh(f[2] / 0.005)
        + 0.30 * math.tanh(f[3] / 0.005)
        + 0.35 * math.tanh(f[4] / 0.005)
    )
    pos = neg = 0
    for k in range(5):
        if f[k] > 0:
            pos += 1
        elif f[k] < 0:
            neg += 1
    cons = 1.0 if (pos + neg) and (pos == 0 or neg == 0) else 0.5
    mom *= cons
    cl = lambda x: max(-1.0, min(1.0, x))
    tech = (f[7] + cl(f[8] * 100) + cl(f[9] * 1000) + cl(f[10] * 100)) / 4
    r = (f[6] - 50) / 50
    mr = 0.0
    if abs(r) > 0.25:
        mr = -r * 0.3
    if abs(r) > 0.5:
        mr += -r * 0.2
    if cons == 1.0 and abs(mom) > 0.15:
        mr = 0.0
    elif cons >= 0.5 and abs(mom) > 0.4:
        mr *= 0.3
    pe = (max(f[12], f[13]) - 0.5) * 2
    ppe = pe * (1.0 if mom > 0 else -1.0) if abs(mom) > 0.05 else 0.0
    s[0] = mom
    s[1] = tech
    s[2] = ex[0]
    s[3] = mr
    s[4] = ex[1]
    s[5] = ex[2]
    s[6] = ex[3]
    s[7] = ex[4]
    s[8] = ex[5]
    s[9] = ex[6]
    s[10] = -0.5 if hour in (22, 23) else (0.2 if 14 <= hour <= 20 else 0.0)
    s[11] = ex[7]
    s[12] = ex[8]
    s[13] = ex[9]
    s[14] = ex[10]
    s[15] = ex[11]
    s[16] = ppe
    if time_norm < 0.3:
        s[17] = -(w[0] * mom + w[2] * s[2] + w[3] * mr) * (1 - time_norm / 0.3) * 0.5
    return s, cons


@njit(cache=True)
def raw_probability(s, cons, w):
    """Before smoothing and before the pull to Kalshi's price. Exactly 0.5 = no opinion."""
    adj = 0.0
    act = bull = 0
    for i in range(18):
        adj += w[i] * s[i]
        if abs(s[i]) > 0.05:
            act += 1
            bull += s[i] > 0
    if act < 3:
        adj = 0.0
    elif max(bull, act - bull) / act < 0.60:
        adj *= 0.3
    mx = 0.26
    if cons == 1.0 and abs(s[0]) > 0.3:
        mx = 0.26 + (abs(s[0]) - 0.3) / 0.7 * (0.45 - 0.26)
    p = 0.5 + max(-mx, min(mx, adj))
    return 0.5 if abs(p - 0.5) < 0.03 else p


@njit(cache=True)
def smooth(p, prev):
    if prev == prev and abs(p - prev) < 0.08:
        return 0.75 * p + 0.25 * prev
    return p


@njit(cache=True)
def anchor(p, implied):
    if p != 0.5:
        a = 0.35 if (p > 0.5) == (implied > 0.5) else 0.40
        p = (1 - a) * p + a * implied
    return max(0.05, min(0.95, p))
