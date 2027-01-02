"""Chance check. All inputs except Kalshi's own are moved by whole days against price and result; the whole ladder of models is run again; the best score is kept."""

import json, sys, time
import numpy as np
from . import ladder as wf
from .ladder import FO, M, N, S, T, X, day, ix, m, y
from .paths import DATA

REP = int(sys.argv[1]) if len(sys.argv) > 1 else 199
PAR = int(sys.argv[2]) if len(sys.argv) > 2 else 3
from concurrent.futures import ProcessPoolExecutor

X0 = X.copy()
kc = np.array([n.startswith("k_") for n in N])
days = np.unique(day)
nd = len(days)
pos = {int(t): i for i, t in enumerate(T)}
first = int(days[0])
span = int(days[-1] - days[0] + 1)


def shifted(s):
    j = np.empty(len(T), int)
    for i, t in enumerate(T):
        q = int(t) + s * 86400
        if q // 86400 > days[-1]:
            q -= span * 86400
        k = pos.get(q)
        if k is None:
            k = min(np.searchsorted(T, q), len(T) - 1)
        j[i] = k
    Z = X0.copy()
    Z[:, ~kc] = X0[j][:, ~kc]
    g = ix["fv_gap"]
    Z[:, g] = Z[:, ix["fv"]] - Z[:, ix["k_logit"]]
    return Z


def ladder(s):
    wf.X[:] = shifted(s) if s else X0
    P = {}
    for n, f in M.items():
        if n in ("kalshi",):
            continue
        p = np.full(len(y), np.nan)
        for a, b in FO:
            q = (T >= a) & (T < b)
            p[q] = f(np.flatnonzero(T < a - 86400), np.flatnonzero(q))
        P[n] = p
    P["blend"] = S(np.mean([np.log(P[k] / (1 - P[k])) for k in ("all_ridge", "gbm_all", "kalshi+fv")], 0))
    q = ~np.isnan(P["blend"])
    r = {n: float(1e4 * np.mean((p[q] - y[q]) ** 2 - (m[q] - y[q]) ** 2)) for n, p in P.items()}
    a0 = np.mean((m[q] >= 0.5) == y[q])
    ac = {n: float(100 * (np.mean((p[q] >= 0.5) == y[q]) - a0)) for n, p in P.items()}
    return s, min(r.values()), min(r, key=r.get), max(ac.values()), r["blend"], r["kalshi+fv"]


if __name__ == "__main__":
    t0 = time.time()
    g = np.random.default_rng(20261231)
    sh = list(g.choice(np.arange(7, span - 7), min(REP, span - 14), replace=False))
    O = []
    print("span", span, "possible shifts", span - 14)
    with ProcessPoolExecutor(PAR) as Xe:
        for k, r in enumerate(Xe.map(ladder, [0] + [int(s) for s in sh])):
            O.append(r)
            if k % 20 == 0:
                print(k, r, round(time.time() - t0), flush=True)
                json.dump(O, open(DATA / "perm.json", "w"))
    json.dump(O, open(DATA / "perm.json", "w"))
    ob = O[0]
    nul = np.array([r[1] for r in O[1:]])
    na = np.array([r[3] for r in O[1:]])
    nb = np.array([r[4] for r in O[1:]])
    print("observed best", ob)
    print("null best: pct", np.percentile(nul, [0, 1, 5, 50, 95]).round(2), "p", (1 + np.sum(nul <= ob[1])) / (1 + len(nul)))
    print(
        "accuracy gain best observed",
        ob[3],
        "null",
        np.percentile(na, [5, 50, 95]).round(2),
        "p",
        (1 + np.sum(na >= ob[3])) / (1 + len(na)),
    )
    print("blend null", np.percentile(nb, [0, 5, 50]).round(2), round(time.time() - t0))
