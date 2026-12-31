"""Coinbase trades around decision moments. python cbticks.py LIST.json OUTDIR THREADS RPS
LIST = [[ticker, decision_ts], ...]; saves per moment the trades (id,time,price,size,side) back to at least NEED ticker messages."""

import bisect
import json
import os
import random
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import numpy as np

U = "https://api.exchange.coinbase.com/products/BTC-USD/trades?limit=%d&after=%d"
L = json.load(open(sys.argv[1]))
OUT = sys.argv[2]
TH = int(sys.argv[3])
RPS = float(sys.argv[4])
NEED = 4300
os.makedirs(OUT, exist_ok=True)
lk = threading.Lock()
nxt = [time.time()]
cnt = [0, 0]


def get(lim, a):
    for k in range(12):
        with lk:
            t = max(time.time(), nxt[0])
            nxt[0] = t + 1 / RPS
        time.sleep(max(0, t - time.time()))
        try:
            with urllib.request.urlopen(
                urllib.request.Request(U % (lim, a), headers={"User-Agent": "candles"}), timeout=20
            ) as r:
                cnt[0] += 1
                return json.load(r)
        except urllib.error.HTTPError:
            cnt[1] += 1
            time.sleep(1 + k * random.random() * 2)
        except Exception:
            cnt[1] += 1
            time.sleep(1 + k)
    raise RuntimeError("gave up")


P = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
A = "idx.json"
IDX = sorted(map(tuple, json.load(open(A)))) if os.path.exists(A) else []
if not IDX:
    ids = list(range(970_000_000, 1_207_200_000, 250_000))
    with ThreadPoolExecutor(8) as X:
        IDX = sorted((x[0]["trade_id"], P(x[0]["time"])) for x in X.map(lambda i: get(1, i), ids) if x)
    json.dump(IDX, open(A, "w"))
    print("index", len(IDX), flush=True)
IT = [t for _, t in IDX]
PT = list(IDX)


def note(q):
    with lk:
        bisect.insort(PT, q)


def newest():
    """The index was made once. Moments after its end need the market's newest trade as the far end of the search."""
    if L and max(T for _, T in L) > PT[-1][1]:
        x = latest()
        note((x["trade_id"], P(x["time"])))


def latest():
    with urllib.request.urlopen(
        urllib.request.Request(U.split("&after")[0] % 1, headers={"User-Agent": "candles"}), timeout=20
    ) as r:
        return json.load(r)[0]


def find(T):
    with lk:
        j = bisect.bisect_left(PT, T, key=lambda q: q[1])
        a, b = PT[max(j - 1, 0)], PT[min(j, len(PT) - 1)]
    for _ in range(9):  # secant search until the trade is 0 to 40 s after T
        if b[0] - a[0] <= 1500:
            return b[0]
        f = (T - a[1]) / max(b[1] - a[1], 1e-9)
        g = int(a[0] + min(max(f, 0.01), 0.99) * (b[0] - a[0]))
        x = get(1, g + 1)[0]
        q = (x["trade_id"], P(x["time"]))
        note(q)
        if q[1] >= T:
            if q[1] - T < 25:
                return q[0]
            b = q
        else:
            a = q
    return b[0]


def one(j):
    tk, T = j
    f = f"{OUT}/{tk}.npz"
    if os.path.exists(f):
        return
    try:
        i = find(T) + 1
        R = []

        while True:
            d = get(1000, i)
            if not d:
                break
            for x in d:
                t = P(x["time"])
                if t < T:
                    R.append(
                        (x["trade_id"], t, float(x["price"]), float(x["size"]), x["side"] == "sell")
                    )  # side = maker side: maker sell = taker buy
            i = d[-1]["trade_id"]
            note((i, P(d[-1]["time"])))
            if R and (sum(1 for r in R if r[1] <= T - 100) >= 3605 or T - R[-1][1] >= 1905):
                break
        R = R[::-1]
        i = bisect.bisect_left(PT, T, key=lambda q: q[1])
        if i == len(PT):
            raise RuntimeError("no trade after this moment is known, so the last one may be old")
        np.savez_compressed(
            f,
            id=np.array([r[0] for r in R]),
            t=np.array([r[1] for r in R]),
            p=np.array([r[2] for r in R]),
            q=np.array([r[3] for r in R], np.float32),
            tb=np.array([r[4] for r in R]),
        )
    except Exception as e:
        print("ERR", tk, e, flush=True)


newest()
t0 = time.time()
with ThreadPoolExecutor(TH) as X:
    for k, _ in enumerate(X.map(one, L)):
        if k % 100 == 99:
            print(k + 1, len(L), round(time.time() - t0), "requests", cnt, flush=True)
print("DONE", len(L), round(time.time() - t0), cnt, flush=True)
