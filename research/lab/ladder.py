"""The model ladder: one family of inputs at a time, all together, trees, and the blend that was frozen. Walk-forward by month on older windows.
python -m research.lab.ladder [mark]"""

import datetime as D, os, sys, time
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
import lightgbm as lgb
from . import data
from .paths import DATA

cp = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() and sys.argv[0].endswith("ladder.py") else 10
d = data.load(cp)
X = d["X"].astype(float)
N = d["names"]
y = d["y"]
m = d["mid"]
T = d["T"]
day = (T // 86400).astype(int)
ix = {n: i for i, n in enumerate(N)}
u = lambda *a: int(D.datetime(2026, *a, tzinfo=D.timezone.utc).timestamp())
FO = [(u(k, 1), u(k + 1, 1)) for k in (5, 6, 7, 8)]
lo = X[:, ix["k_logit"]]
S = lambda z: 1 / (1 + np.exp(-z))
LL = lambda p: -(y * np.log(np.clip(p, 1e-4, 1 - 1e-4)) + (1 - y) * np.log(np.clip(1 - p, 1e-4, 1 - 1e-4)))


def ridge(cols, C):
    def f(tr, te):
        Z = X[:, [ix[c] for c in cols]]
        s = StandardScaler().fit(Z[tr])
        a = np.clip(s.transform(Z), -5, 5)
        return LogisticRegression(C=C, max_iter=300).fit(a[tr], y[tr]).predict_proba(a[te])[:, 1]

    return f


def gbm(cols, rounds=150, lr=0.02, leaves=7, mdl=200, off=True, ff=0.5, seeds=(1, 2, 3)):
    def f(tr, te):
        Z = X[:, [ix[c] for c in cols]]
        if off:
            q = LogisticRegression(C=1e3).fit(lo[tr, None], y[tr])
            o = q.decision_function(lo[:, None])
        else:
            o = np.zeros(len(y))
        r = 0
        for s in seeds:
            b = lgb.train(
                dict(
                    objective="binary",
                    learning_rate=lr,
                    num_leaves=leaves,
                    min_data_in_leaf=mdl,
                    feature_fraction=ff,
                    bagging_fraction=0.7,
                    bagging_freq=1,
                    lambda_l2=20,
                    verbose=-1,
                    seed=s,
                    num_threads=int(os.environ.get("LT", "3")),
                    boost_from_average=False,
                ),
                lgb.Dataset(Z[tr], y[tr], init_score=o[tr]),
                rounds,
            )
            r = r + b.predict(Z[te], raw_score=True)
        return S(o[te] + r / len(seeds))

    return f


fam = dict(
    order_flow=[n for n in N if n.startswith(("tk", "ofz", "absorb", "volsurp", "ntr"))],
    book=["depth_imb", "ddepth5"],
    kalshi_moves=["k_spread", "k_dlogit1", "k_dlogit2", "k_dlogit3", "k_hi", "k_lo", "k_vol", "k_volratio"],
    other_coins=[n for n in N if n.split("_")[0] in ("ETH", "SOL", "XRP", "DOGE", "BNB") or n.startswith("fut_")],
    futures=["basis_mom5", "prem_bp", "dprem_bp", "fund_bp", "doi15", "doi60", "lsr", "oi_x_ret"],
    trend=[n for n in N if n[0] == "r" and n[1:].isdigit()] + ["pe60", "pe300", "pe900", "rngpos", "twap_gap"],
    regime=["lvol", "vr_5_60", "vr_1_15", "vr_60_240", "h_sin", "h_cos", "weekend"],
    earlier_windows=["prev1", "prev2", "prev3", "streak"],
    distance=["z", "z300", "z900", "z3600", "fv"],
)
base = ["k_logit", "fv"]
M = {
    "kalshi": lambda tr, te: m[te],
    "kalshi_recal": ridge(["k_logit"], 1e3),
    "fair_value": lambda tr, te: S(X[te][:, ix["fv"]]),
    "kalshi+fv": ridge(base, 1e2),
}
for k, v in fam.items():
    M["+" + k] = ridge(base + [c for c in v if c not in base], 0.02)
M["all_ridge"] = ridge(N, 0.003)
M["gbm_all"] = gbm(N)
M["gbm_small"] = gbm(base + fam["distance"][:4] + fam["kalshi_moves"] + ["r5", "r15", "r30", "r60", "tk10", "tk60"])
M["gbm_no_kalshi"] = gbm([n for n in N if not n.startswith("k_") and n != "fv_gap"], rounds=300, off=False)
if __name__ == "__main__":
    t0 = time.time()
    P = {}
    te_all = np.zeros(len(y), bool)
    for a, b in FO:
        te_all |= (T >= a) & (T < b)
    for n, f in M.items():
        p = np.full(len(y), np.nan)
        for a, b in FO:
            p[(T >= a) & (T < b)] = f(np.flatnonzero(T < a - 86400), np.flatnonzero((T >= a) & (T < b)))
        P[n] = p
    P["blend"] = S(np.mean([np.log(P[k] / (1 - P[k])) for k in ("all_ridge", "gbm_all", "kalshi+fv")], 0))
    q = te_all
    dd = day[q]
    ud, inv = np.unique(dd, return_inverse=True)
    g = np.random.default_rng(1)
    w = g.multinomial(len(ud), np.ones(len(ud)) / len(ud), 2000)
    cn = np.bincount(inv).astype(float)
    ci = lambda x: np.percentile((w @ np.bincount(inv, x)) / (w @ cn), [2.5, 97.5])
    print("n", q.sum(), "secs", round(time.time() - t0))
    base_ = P["kalshi"][q]
    yq = y[q]
    for n, p in P.items():
        p = p[q]
        a = ((p >= 0.5) == yq).astype(float)
        a0 = ((base_ >= 0.5) == yq).astype(float)
        db = (p - yq) ** 2 - (base_ - yq) ** 2
        c = ci(db) * 1e4
        ca = ci(a - a0) * 100
        print(
            f"{n:18s} acc {a.mean():.4f}  acc-kalshi {100 * (a - a0).mean():+.2f}pp [{ca[0]:+.2f},{ca[1]:+.2f}]  brier {np.mean((p - yq) ** 2):.5f} diff x1e4 {1e4 * db.mean():+.1f} [{c[0]:+.1f},{c[1]:+.1f}] logloss {LL(np.where(q, np.nan_to_num(P[n], nan=0.5), 0.5))[q].mean():.5f}"
        )
    np.savez_compressed(DATA / f"out/wf_{cp}.npz", tick=d["tick"][q], y=yq, **{k: v[q] for k, v in P.items()})
