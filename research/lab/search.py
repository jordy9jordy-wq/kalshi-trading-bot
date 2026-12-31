"""Bounded random search: 40 tree settings and 20 linear settings, walk-forward Brier on the older windows."""

import json, time
import numpy as np
from .ladder import FO, T, base, fam, gbm, m, ridge, y
from .paths import DATA
from concurrent.futures import ProcessPoolExecutor

g = np.random.default_rng(7)
J = []
F = list(fam)
for k in range(40):
    use = [f for f in F if g.random() < 0.6] or ["distance"]
    J.append(
        (
            "gbm",
            dict(
                rounds=int(g.choice([50, 100, 150, 250, 400])),
                lr=float(g.choice([0.01, 0.02, 0.04])),
                leaves=int(g.choice([3, 5, 7, 15])),
                mdl=int(g.choice([100, 200, 400, 800])),
                ff=float(g.choice([0.3, 0.5, 0.8])),
            ),
            use,
        )
    )
for k in range(20):
    J.append(("ridge", dict(C=float(10 ** g.uniform(-4, 0))), [f for f in F if g.random() < 0.6] or ["distance"]))


def run(j):
    kind, h, use = j
    cols = base + [c for f in use for c in fam[f] if c not in base]
    f = gbm(cols, seeds=(1,), **h) if kind == "gbm" else ridge(cols, **h)
    p = np.full(len(y), np.nan)
    fo = []
    for a, b in FO:
        s = (T >= a) & (T < b)
        p[s] = f(np.flatnonzero(T < a - 86400), np.flatnonzero(s))
        fo.append(float(np.mean((p[s] - y[s]) ** 2 - (m[s] - y[s]) ** 2) * 1e4))
    q = ~np.isnan(p)
    return dict(
        kind=kind,
        **h,
        families=use,
        brier=float(np.mean((p[q] - y[q]) ** 2)),
        acc=float(np.mean((p[q] >= 0.5) == y[q])),
        diff_vs_kalshi_x1e4=round(float(np.mean(fo)), 2),
        folds=[round(x, 1) for x in fo],
    )


if __name__ == "__main__":
    t = time.time()
    with ProcessPoolExecutor(3) as X:
        O = list(X.map(run, J))
    json.dump(O, open(DATA / "search.json", "w"), indent=0)
    O.sort(key=lambda r: r["brier"])
    print(round(time.time() - t), "s")
    for r in O[:6] + O[-3:]:
        print({k: (round(v, 5) if isinstance(v, float) else v) for k, v in r.items()})
    print(
        "accuracy range over all 60",
        min(r["acc"] for r in O),
        max(r["acc"] for r in O),
        "median diff",
        np.median([r["diff_vs_kalshi_x1e4"] for r in O]),
    )
