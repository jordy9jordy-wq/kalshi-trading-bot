"""Scores and ranges. Whole days are drawn with replacement, because windows of one day are not independent."""

from __future__ import annotations

import numpy as np

EPS = 1e-4


def side(p: np.ndarray) -> np.ndarray:
    """YES when the chance is one half or more: Kalshi settles a tie as YES."""
    return np.asarray(p) >= 0.5


def correct(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    return (side(p) == (np.asarray(y) == 1)).astype(float)


def brier(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    return (np.asarray(p) - y) ** 2


def log_loss(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    q = np.clip(p, EPS, 1 - EPS)
    return -(y * np.log(q) + (1 - y) * np.log(1 - q))


def balanced_accuracy(p: np.ndarray, y: np.ndarray) -> float:
    c = correct(p, y)
    return float((c[y == 1].mean() + c[y == 0].mean()) / 2)


class Days:
    """Bootstrap weights per day (or block of days), shared by every measure so that differences stay paired."""

    def __init__(self, t: np.ndarray, draws: int = 10_000, block: int = 1, seed: int = 20261231) -> None:
        d = (np.asarray(t) // (86400 * block)).astype(int)
        self.u, self.inv = np.unique(d, return_inverse=True)
        g = np.random.default_rng(seed)
        n = len(self.u)
        self.w = g.multinomial(n, np.ones(n) / n, draws).astype(float)
        self.n = np.bincount(self.inv).astype(float)

    def sums(self, x: np.ndarray) -> np.ndarray:
        return self.w @ np.bincount(self.inv, np.asarray(x, float), minlength=len(self.u))

    def mean(self, x: np.ndarray) -> np.ndarray:
        return self.sums(x) / (self.w @ self.n)

    def ratio(self, a: np.ndarray, b: np.ndarray) -> np.ndarray:
        return self.sums(a) / self.sums(b)


def rng(x: np.ndarray, level: float = 95) -> list[float]:
    a = (100 - level) / 2
    return [float(v) for v in np.percentile(x, [a, 100 - a])]


def compare(
    p0: np.ndarray,
    p1: np.ndarray,
    y: np.ndarray,
    t: np.ndarray,
    c0: np.ndarray | None = None,
    block: int = 1,
    draws: int = 10_000,
) -> dict:
    """Old forecast p0 against new forecast p1 on the same windows. c0 replaces the old forecast's right/wrong (tie readings)."""
    a0 = correct(p0, y) if c0 is None else c0
    a1 = correct(p1, y)
    D = Days(t, draws, block)
    up = 100 * (D.ratio(a1, a0) - 1)
    db, dl = brier(p1, y) - brier(p0, y), log_loss(p1, y) - log_loss(p0, y)
    return dict(
        n=int(len(y)),
        days=int(len(D.u)),
        acc_old=float(a0.mean()),
        acc_new=float(a1.mean()),
        points=float(100 * (a1.mean() - a0.mean())),
        points_range=rng(100 * D.mean(a1 - a0)),
        uplift=float(100 * (a1.mean() / a0.mean() - 1)),
        uplift_range=rng(up),
        error_cut=float(100 * (a1.mean() - a0.mean()) / (1 - a0.mean())),
        chance_uplift_8=float(np.mean(up >= 8)),
        chance_uplift_10=float(np.mean(up >= 10)),
        both_right=int(np.sum((a0 == 1) & (a1 == 1))),
        only_new=int(np.sum((a0 < 1) & (a1 == 1))),
        only_old=int(np.sum((a0 == 1) & (a1 == 0))),
        both_wrong=int(np.sum((a0 < 1) & (a1 == 0))),
        brier_old=float(brier(p0, y).mean()),
        brier_new=float(brier(p1, y).mean()),
        brier_diff=float(db.mean()),
        brier_range=rng(D.mean(db)),
        logloss_old=float(log_loss(p0, y).mean()),
        logloss_new=float(log_loss(p1, y).mean()),
        logloss_diff=float(dl.mean()),
        logloss_range=rng(D.mean(dl)),
        balanced_old=balanced_accuracy(p0, y),
        balanced_new=balanced_accuracy(p1, y),
    )


def reliability(p: np.ndarray, y: np.ndarray, t: np.ndarray, edges: np.ndarray | None = None) -> list[dict]:
    e = np.linspace(0, 1, 11) if edges is None else edges
    out = []
    for a, b in zip(e[:-1], e[1:], strict=True):
        q = (p >= a) & ((p < b) | (b == e[-1]))
        if q.sum() == 0:
            continue
        r = rng(Days(t[q], 2000).mean(y[q])) if q.sum() >= 20 else [None, None]
        out.append(
            dict(
                low=float(a),
                high=float(b),
                n=int(q.sum()),
                said=float(p[q].mean()),
                was=float(y[q].mean()),
                was_range=r,
            )
        )
    return out


def sign_test(only_new: int, only_old: int) -> float:
    """Exact two-sided McNemar test on the windows the two forecasts judged differently."""
    from scipy.stats import binomtest

    n = only_new + only_old
    return float(binomtest(only_new, n, 0.5).pvalue) if n else 1.0
