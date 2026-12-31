"""Bounded trial: a small convolution net on the last 10 minutes of one-second trading (price moves, taker buying, volume), added on top of
Kalshi's price. 3 seeds, walk-forward by month, one fixed design, nothing tuned."""

import numpy as np, time
import torch, torch.nn as nn
from .ladder import FO, T, X, day, ix, lo, m, y
from .paths import DATA

torch.set_num_threads(3)
S0 = 1773532800
A = {k: np.load(DATA / f"out/s_{k}.npy", mmap_mode="r") for k in ("c", "v", "tb")}
i = (T - S0).astype(int)
L = 600


def seq():
    c = np.stack([np.log(np.asarray(A["c"][j - L - 1 : j], float)) for j in i])
    v = np.stack([np.asarray(A["v"][j - L : j], float) for j in i])
    b = np.stack([np.asarray(A["tb"][j - L : j], float) for j in i])
    r = np.diff(c, axis=1)
    n = len(i)
    r5 = r.reshape(n, 120, 5).sum(2)
    v5 = v.reshape(n, 120, 5).sum(2)
    s5 = (2 * b - v).reshape(n, 120, 5).sum(2)
    sd = np.exp(X[:, ix["lvol"]]) / 1e4 * np.sqrt(5)
    r5 = np.clip(r5 / sd[:, None], -6, 6)
    vm = v5.mean(1, keepdims=True) + 1e-9
    dist = np.clip(
        (c[:, 1:].reshape(n, 120, 5)[:, :, -1] - c[:, -1:] + X[:, [ix["dist_bp"]]] / 1e4) / sd[:, None] / np.sqrt(120), -6, 6
    )
    return np.stack([r5, np.clip(s5 / vm, -6, 6), np.log1p(v5 / vm), dist], 1).astype(np.float32)


class Net(nn.Module):
    def __init__(s):
        super().__init__()
        s.c = nn.Sequential(
            nn.Conv1d(4, 16, 5, 2, 2), nn.GELU(), nn.Conv1d(16, 16, 5, 2, 2), nn.GELU(), nn.Conv1d(16, 16, 5, 2, 2), nn.GELU()
        )
        s.h = nn.Sequential(nn.Dropout(0.3), nn.Linear(16 * 15 + 3, 16), nn.GELU(), nn.Linear(16, 1))
        nn.init.zeros_(s.h[-1].weight)
        nn.init.zeros_(s.h[-1].bias)

    def forward(s, q, e):
        return s.h(torch.cat([s.c(q).flatten(1), e], 1))[:, 0]


if __name__ == "__main__":
    t0 = time.time()
    Q = torch.tensor(seq())
    E = torch.tensor(np.stack([lo, X[:, ix["fv"]], X[:, ix["lvol"]]], 1).astype(np.float32))
    Y = torch.tensor(y.astype(np.float32))
    P = np.full((3, len(y)), np.nan)
    for sd in range(3):
        for a, b in FO:
            tr = np.flatnonzero(T < a - 86400)
            te = np.flatnonzero((T >= a) & (T < b))
            va = tr[-len(tr) // 6 :]
            tn = tr[: -len(tr) // 6]
            torch.manual_seed(sd)
            n = Net()
            op = torch.optim.AdamW(n.parameters(), 1e-3, weight_decay=0.05)
            mu, ss = E[tn].mean(0), E[tn].std(0)
            e = (E - mu) / ss
            off = E[:, 0]
            best = (9, None)
            bad = 0
            for ep in range(25):
                n.train()
                o = torch.randperm(len(tn))
                for k in range(0, len(tn), 256):
                    j = torch.as_tensor(tn[o[k : k + 256].numpy()])
                    l = nn.functional.binary_cross_entropy_with_logits(off[j] + n(Q[j], e[j]), Y[j])
                    op.zero_grad()
                    l.backward()
                    op.step()
                n.eval()
                with torch.no_grad():
                    vl = nn.functional.binary_cross_entropy_with_logits(off[va] + n(Q[va], e[va]), Y[va]).item()
                if vl < best[0] - 1e-5:
                    best = (vl, {k: v.clone() for k, v in n.state_dict().items()})
                    bad = 0
                else:
                    bad += 1
                    if bad >= 4:
                        break
            n.load_state_dict(best[1])
            n.eval()
            with torch.no_grad():
                P[sd, te] = torch.sigmoid(off[te] + n(Q[te], e[te])).numpy()
        q = ~np.isnan(P[sd])
        print(
            "seed",
            sd,
            "acc",
            np.mean((P[sd, q] >= 0.5) == y[q]).round(4),
            "brier diff x1e4",
            round(1e4 * np.mean((P[sd, q] - y[q]) ** 2 - (m[q] - y[q]) ** 2), 1),
            round(time.time() - t0),
            "s",
            flush=True,
        )
    p = P.mean(0)
    q = ~np.isnan(p)
    dd = day[q]
    _, inv = np.unique(dd, return_inverse=True)
    g = np.random.default_rng(1)
    nd = inv.max() + 1
    w = g.multinomial(nd, np.ones(nd) / nd, 2000)
    db = (p[q] - y[q]) ** 2 - (m[q] - y[q]) ** 2
    c = np.percentile((w @ np.bincount(inv, db)) / (w @ np.bincount(inv)), [2.5, 97.5]) * 1e4
    print(
        "mean of 3: acc",
        np.mean((p[q] >= 0.5) == y[q]).round(4),
        "brier",
        np.mean((p[q] - y[q]) ** 2).round(5),
        "diff x1e4",
        round(1e4 * db.mean(), 1),
        c.round(1),
        "params",
        sum(x.numel() for x in Net().parameters()),
    )
    np.save("out/nn10.npy", p)
