"""Old bot replayed on the trades it would have received. Writes forecasts only, never results. python replay.py LIST TICKDIR ETH OUT"""

import csv
import datetime as D
import glob
import io
import json
import math
import os
import sqlite3
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from . import incumbent as I
from .paths import DATA

B = f"{DATA}/"
db = sqlite3.connect(B + "raw/k.db")
META = {t: (o, c) for t, o, c in db.execute("select ticker,open_ts,close_ts from m")}
RES = {c: 1.0 if r == "yes" else 0.0 for c, r in db.execute("select close_ts,result from m")}
FR = []
for f in sorted(glob.glob(B + "raw/um/BTCUSDT-fundingRate*.zip")):
    z = zipfile.ZipFile(f)
    FR += [
        (int(r["calc_time"]) / 1000, float(r["last_funding_rate"]))
        for r in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0])))
    ]
FR = np.array(sorted(FR))
STEP = 4.08
CYC = 26


def bias(o):
    """The bot's own rule on the last five settled windows. The newest one closed at this window's open, 5 minutes before T."""
    a = b = 0.0
    for i in range(5):
        v = RES.get(o - 900 * i)
        if v is not None:
            a += 0.7**i * v
            b += 0.7**i
    return 2 * a / b - 1 if b else 0.0


def one(a):
    tk, T, f, eth = a
    if not os.path.exists(f):
        return None
    o, c = META[tk]
    q = (
        sqlite3.connect(B + "raw/k.db")
        .execute("select bc,ac from k where ticker=? and end_ts=?", (tk, int(T)))
        .fetchone()
    )
    if not q or q[0] is None or q[1] is None:
        return (tk, T, "no price")
    m = (q[0] + q[1]) / 2
    z = np.load(f)
    t, p, v = z["t"], z["p"], z["q"].astype(float)
    if not (t < T).all():
        return (tk, T, "trades after T")
    if np.searchsorted(t, T - STEP * (CYC - 1), "right") < 2:
        return (tk, T, "no trades")
    ex = np.zeros(12)
    ex[3] = bias(o)
    j = np.searchsorted(FR[:, 0], T, "right") - 1
    ex[7] = -math.tanh((FR[j, 1] - 1e-4) / 3e-4)
    if eth and eth[0] is not None and eth[1] is not None:
        ex[4] = math.tanh(((eth[0] + eth[1]) / 2 - m) / 0.15)
    prev = float("nan")
    hist = []
    for k in range(CYC - 1, -1, -1):
        u = T - STEP * k
        n = np.searchsorted(t, u, "right")
        f_ = I.tick_features(
            p, v, np.searchsorted(t, u - 1800), np.searchsorted(t, u - 900), np.searchsorted(t, u - 60), n
        )
        h = D.datetime.fromtimestamp(u, D.timezone.utc).hour
        s, cn = I.signals(f_, min(1.0, (c - u) / 900), h, ex, I.W)
        raw = I.raw_probability(s, cn, I.W)
        prev = I.smooth(raw, prev)
        hist.append(np.r_[s, cn])
    n = len(t)
    return (
        tk,
        T,
        "ok",
        I.anchor(prev, m),
        prev,
        raw,
        m,
        np.array(hist),
        float(T - t[max(0, n - 3600)]),
        float(T - t[max(0, n - 1200)]),
        f_,
    )


if __name__ == "__main__":
    L, dr, E, out = sys.argv[1:5]
    L = json.load(open(L))
    E = json.load(open(E))
    J = [(t, T, f"{dr}/{t}.npz", E.get(t)) for t, T in L]
    with ProcessPoolExecutor(3) as X:
        O = [r for r in X.map(one, J, chunksize=20) if r]
    ok = [r for r in O if r[2] == "ok"]
    print(
        "listed",
        len(L),
        "fetched",
        len(O),
        "usable",
        len(ok),
        "dropped",
        {k: sum(r[2] == k for r in O) for k in ("no price", "no trades", "trades after T")},
    )
    np.savez_compressed(
        out,
        tick=np.array([r[0] for r in ok]),
        T=np.array([r[1] for r in ok], float),
        p=np.array([r[3] for r in ok]),
        own=np.array([r[4] for r in ok]),
        raw=np.array([r[5] for r in ok]),
        mid=np.array([r[6] for r in ok]),
        hist=np.array([r[7] for r in ok], np.float32),
        back3600=np.array([r[8] for r in ok]),
        back1200=np.array([r[9] for r in ok]),
        tf=np.array([r[10] for r in ok]),
    )
