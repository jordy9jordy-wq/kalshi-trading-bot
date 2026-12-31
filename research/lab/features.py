"""Everything a forecast may know at the decision second T, for each window and minutes-left mark. Nothing at or after T is read.
Output feat_<cp>.npz: X (float32), names, tick (ticker), close (unix), mid/bid/ask at T. Results are NOT stored here."""

import csv
import datetime as dtm
import glob
import io
import math
import sqlite3
import os
import sys
import zipfile

import numpy as np

from .paths import DATA, SHARED

D = f"{DATA}/"
S0 = 1773532800  # first second of the 1-second arrays
C = np.load(D + "out/s_c.npy").astype(np.float64)
V = np.load(D + "out/s_v.npy").astype(np.float64)
N = np.load(D + "out/s_n.npy").astype(np.float64)
TB = np.load(D + "out/s_tb.npy").astype(np.float64)
H = np.load(D + "out/s_h.npy").astype(np.float64)
L = np.load(D + "out/s_l.npy").astype(np.float64)
LC = np.log(C)
R = np.diff(LC, prepend=LC[0])
cs = lambda x: np.r_[0.0, np.cumsum(x)]
cC = cs(C)
cV = cs(V)
cTB = cs(TB)
cN = cs(N)
cR2 = cs(R * R)
cAR = cs(np.abs(R))
R5 = np.zeros_like(LC)
R5[5:] = LC[5:] - LC[:-5]
cR52 = cs(R5 * R5 / 5)
z = np.load(SHARED / "binance_1min_10coins.npz")
mt = z["t"]
M0 = int(mt[0])
assert (np.diff(mt) == 60).all()
MC = {k: np.log(z[k + "_c"].astype(float)) for k in ("BTC", "ETH", "SOL", "XRP", "DOGE", "BNB")}
MTB = {k: (z[k + "_tb"].astype(float), z[k + "_v"].astype(float)) for k in ("BTC", "ETH", "SOL")}
dt, db_, da = z["d_t"], z["d_bid"].astype(float), z["d_ask"].astype(float)


def rd(g, cols, tc, cv=lambda s: int(s) / 1000):
    o = []
    for f in sorted(glob.glob(D + g)):
        zf = zipfile.ZipFile(f)
        r = csv.DictReader(io.TextIOWrapper(zf.open(zf.namelist()[0])))
        o += [[cv(x[tc])] + [float(x[c] or "nan") for c in cols] for x in r]
    a = np.array(o)
    return a[np.argsort(a[:, 0], kind="stable")]


PM = rd("raw/um/prem/*.zip", ["close"], "close_time")
FR = rd("raw/um/BTCUSDT-fundingRate*.zip", ["last_funding_rate"], "calc_time")
OI = rd(
    "raw/um/metrics/*.zip",
    ["sum_open_interest", "count_long_short_ratio", "sum_taker_long_short_vol_ratio"],
    "create_time",
    lambda s: dtm.datetime.fromisoformat(s).replace(tzinfo=dtm.timezone.utc).timestamp(),
)


def last(a, T, lag=0, maxage=1e9):
    j = np.searchsorted(a[:, 0], T - lag, "right") - 1
    ok = j >= 0
    j = np.maximum(j, 0)
    ok &= (T - a[j, 0]) <= maxage
    x = a[j, 1:].copy()
    x[~ok] = np.nan
    return x


q = sqlite3.connect(D + "raw/k.db")
W = q.execute(
    "select ticker,open_ts,close_ts,strike from m where ticker in (select ticker from done) and close_ts-open_ts=900 and open_ts>=? order by open_ts",
    (S0 + 90000,),
).fetchall()
K = {}
for t, e, bc, ac, bh, al, vol in q.execute("select ticker,end_ts,bc,ac,bh,al,vol from k"):
    K[t, e] = (bc, ac, bh, al, vol)
PRV = {
    c: (1 if r == "yes" else -1) for c, r in q.execute("select close_ts,result from m")
}  # result of EARLIER windows only
phi = np.vectorize(lambda x: 0.5 * math.erfc(-x / math.sqrt(2)))


def build(cp):
    el = 900 - 60 * cp
    rows = []
    keep = []
    for t, o, c, sk in W:
        T = o + el
        a = K.get((t, T))
        if a is None or a[0] is None or a[1] is None or T - S0 >= len(C) or T > mt[-1] + 60:
            continue
        b, s = a[0], a[1]
        if not (0 <= b < s <= 1) or s - b > 0.2:
            continue
        p = [K.get((t, T - 60 * k)) for k in (1, 2, 3)]
        m = (b + s) / 2
        pm = [(x[0] + x[1]) / 2 if x and x[0] is not None and x[1] is not None else np.nan for x in p]
        rows.append(
            (
                T,
                o,
                c,
                b,
                s,
                m,
                *pm,
                a[2] if a[2] is not None else np.nan,
                a[3] if a[3] is not None else np.nan,
                a[4] or 0,
                sum((K.get((t, T - 60 * k)) or (0, 0, 0, 0, 0))[4] or 0 for k in range(1, 5)),
                p[0][4] if p[0] and p[0][4] else 0,
                sk or np.nan,
                PRV.get(o, 0),
                PRV.get(o - 900, 0),
                PRV.get(o - 1800, 0),
                PRV.get(o - 2700, 0),
            )
        )
        keep.append(t)
    A = np.array(rows, float)
    T = A[:, 0]
    i = (T - S0).astype(int)
    io_ = (A[:, 1] - S0).astype(int)
    F = {}
    lo = lambda x: np.log(np.clip(x, 0.005, 0.995) / (1 - np.clip(x, 0.005, 0.995)))
    m = A[:, 5]
    F["k_logit"] = lo(m)
    F["k_spread"] = A[:, 4] - A[:, 3]
    for k in (1, 2, 3):
        F[f"k_dlogit{k}"] = np.nan_to_num(lo(m) - lo(A[:, 5 + k]))
    F["k_hi"] = np.nan_to_num(A[:, 9] - m)
    F["k_lo"] = np.nan_to_num(m - A[:, 10])
    F["k_vol"] = np.log1p(A[:, 11])
    F["k_volratio"] = np.log1p(A[:, 11]) - np.log1p(A[:, 12] / 4)
    ref = (cC[io_] - cC[io_ - 60]) / 60
    S = C[i - 1]
    lnd = np.log(S / ref)
    F["dist_bp"] = lnd * 1e4
    rv = lambda w: np.sqrt((cR52[i] - cR52[i - w]) / w)  # per-second spread of price, from overlapping 5 s moves
    v = {w: np.maximum(rv(w), 1e-6) for w in (60, 300, 900, 3600, 14400)}
    tau = 60 * cp - 60 + 20.33  # variance time left of a 60-second average
    for w in (300, 900, 3600):
        F[f"z{w}"] = np.clip(lnd / (v[w] * math.sqrt(tau)), -6, 6)
    vb = np.sqrt(0.4 * v[300] ** 2 + 0.4 * v[900] ** 2 + 0.2 * v[3600] ** 2)
    F["z"] = np.clip(lnd / (vb * math.sqrt(tau)), -6, 6)
    F["fv"] = lo(phi(F["z"]))
    F["fv_gap"] = F["fv"] - F["k_logit"]
    F["lvol"] = np.log(vb * 1e4)
    F["vr_5_60"] = np.log(v[300] / v[3600])
    F["vr_1_15"] = np.log(v[60] / v[900])
    F["vr_60_240"] = np.log(v[3600] / v[14400])
    for w in (5, 15, 30, 60, 180, 300, 900, 3600, 14400):
        F[f"r{w}"] = np.clip((LC[i - 1] - LC[i - 1 - w]) / (vb * math.sqrt(w)), -8, 8)
    for w in (10, 30, 60, 300, 900):
        dv = cV[i] - cV[i - w]
        F[f"tk{w}"] = np.where(dv > 0, (2 * (cTB[i] - cTB[i - w]) - dv) / np.maximum(dv, 1e-9), 0)
        F[f"ofz{w}"] = (2 * (cTB[i] - cTB[i - w]) - dv) / np.maximum((cV[i] - cV[i - 3600]) / 3600 * w, 1e-9) ** 1
    F["volsurp60"] = np.log(np.maximum(cV[i] - cV[i - 60], 1e-6) / np.maximum((cV[i] - cV[i - 3600]) / 60, 1e-6))
    F["ntr60"] = np.log((cN[i] - cN[i - 60] + 1) / ((cN[i] - cN[i - 3600]) / 60 + 1))
    F["absorb60"] = F["tk60"] - np.tanh(F["r60"] / 2)
    F["absorb300"] = F["tk300"] - np.tanh(F["r300"] / 2)
    for w in (60, 300, 900):
        F[f"pe{w}"] = (LC[i - 1] - LC[i - 1 - w]) / np.maximum(cAR[i] - cAR[i - w], 1e-12)
    hi = np.array([H[j - 3600 : j].max() for j in i])
    l_ = np.array([L[j - 3600 : j].min() for j in i])
    F["rngpos"] = (S - l_) / np.maximum(hi - l_, 1e-9) * 2 - 1
    F["twap_gap"] = np.clip(np.log(S / ((cC[i] - cC[i - 300]) / 300)) / (vb * 17), -6, 6)
    j = ((T - 60 - M0) // 60).astype(int)
    assert (mt[j] + 60 <= T).all()
    for k in ("ETH", "SOL", "XRP", "DOGE", "BNB"):
        x = MC[k]
        sd = np.array([np.std(np.diff(x[a - 240 : a + 1])) for a in j]) + 1e-9
        bb = np.array([np.std(np.diff(MC["BTC"][a - 240 : a + 1])) for a in j]) + 1e-9
        for w in (1, 5, 15) if k in ("ETH", "SOL") else (5,):
            F[f"{k}_rel{w}"] = np.clip(
                (x[j] - x[j - w]) / (sd * math.sqrt(w)) - (MC["BTC"][j] - MC["BTC"][j - w]) / (bb * math.sqrt(w)), -6, 6
            )
    for k in ("BTC", "ETH", "SOL"):
        tb, vv = MTB[k]
        a1 = tb[j] + tb[j - 1] + tb[j - 2] + tb[j - 3] + tb[j - 4]
        a2 = vv[j] + vv[j - 1] + vv[j - 2] + vv[j - 3] + vv[j - 4]
        F[f"fut_{k}_tk5"] = np.where(a2 > 0, 2 * a1 / np.maximum(a2, 1e-9) - 1, 0)
    F["basis_mom5"] = np.clip(((MC["BTC"][j] - MC["BTC"][j - 5]) - (LC[i - 1] - LC[i - 301])) * 1e4, -10, 10)
    pr = last(PM, T, 0, 600)[:, 0]
    p5 = last(PM, T - 300, 0, 600)[:, 0]
    F["prem_bp"] = np.nan_to_num(pr * 1e4, nan=np.nanmedian(pr * 1e4))
    F["dprem_bp"] = np.nan_to_num((pr - p5) * 1e4)
    F["fund_bp"] = np.nan_to_num(last(FR, T)[:, 0] * 1e4)
    o0 = last(OI, T, 300, 3600)
    o1 = last(OI, T - 900, 300, 3600)
    o2 = last(OI, T - 3600, 300, 3600)
    F["doi15"] = np.nan_to_num(np.clip(np.log(o0[:, 0] / o1[:, 0]) * 1e4, -100, 100))
    F["doi60"] = np.nan_to_num(np.clip(np.log(o0[:, 0] / o2[:, 0]) * 1e4, -200, 200))
    F["lsr"] = np.nan_to_num(np.log(o0[:, 1]) - np.log(o2[:, 1]))
    F["oi_x_ret"] = F["doi15"] / 20 * F["r900"]
    e = np.searchsorted(dt, T, "right") - 1
    ok = (T - dt[e]) <= 180
    F["depth_imb"] = np.where(ok, (db_[e] - da[e]) / np.maximum(db_[e] + da[e], 1e-9), 0)
    f5 = np.searchsorted(dt, T - 300, "right") - 1
    F["ddepth5"] = np.where(ok, F["depth_imb"] - (db_[f5] - da[f5]) / np.maximum(db_[f5] + da[f5], 1e-9), 0)
    hr = (T % 86400) / 3600
    F["h_sin"], F["h_cos"] = np.sin(hr / 12 * np.pi), np.cos(hr / 12 * np.pi)
    dw = (T // 86400 + 4) % 7
    F["weekend"] = ((dw == 0) | (dw == 6)).astype(float)
    F["prev1"], F["prev2"], F["prev3"] = A[:, 15], A[:, 16], A[:, 17]
    F["streak"] = A[:, 15] + 0.7 * A[:, 16] + 0.49 * A[:, 17] + 0.34 * A[:, 18]
    nm = list(F)
    X = np.stack([np.asarray(F[k], float) for k in nm], 1)
    assert np.isfinite(X).all(), [k for k in nm if not np.isfinite(F[k]).all()]
    np.savez_compressed(
        os.environ.get("LAB_OUT", D + "out") + f"/feat_{cp}.npz",
        X=X.astype(np.float32),
        names=np.array(nm),
        tick=np.array(keep),
        T=T,
        close=A[:, 2],
        bid=A[:, 3],
        ask=A[:, 4],
        mid=m,
        strike=A[:, 14],
    )
    print(cp, X.shape, len(W), flush=True)


if __name__ == "__main__":
    for cp in map(int, sys.argv[1:]):
        build(cp)
