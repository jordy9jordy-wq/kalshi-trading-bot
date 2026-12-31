"""Round two: one test for every new idea, on older windows only (rules in research/round_two_protocol.md).

An idea hands in a table: one row per window (ticker), one column per new input, all known 10 minutes before the close.
`evaluate` scores it the same way each time: the same models with and without the new columns, learned month by month from the past only.
"""

from __future__ import annotations

import json

import numpy as np

from . import data, models, stats
from .paths import DATA, PRIMARY
from .walk import FOLDS

OUT = DATA / "out/r2"
LEVELS = (95, 99.3)


def _versus(p0: np.ndarray, p1: np.ndarray, y: np.ndarray, w: stats.Days) -> dict:
    b = stats.brier(p1, y) - stats.brier(p0, y)
    c = stats.correct(p1, y) - stats.correct(p0, y)
    return dict(
        error_e4=1e4 * float(b.mean()),
        points=100 * float(c.mean()),
        **{f"error_range_{v:g}": [1e4 * x for x in stats.rng(w.mean(b), v)] for v in LEVELS},
        points_range_95=[100 * x for x in stats.rng(w.mean(c))],
        other_side=float(np.mean(stats.side(p0) != stats.side(p1))),
    )


def evaluate(idea: str, tick: np.ndarray, F: np.ndarray, cols: list[str], threads: int = 1, note: str = "", save: bool = True) -> dict:
    """`F[i]` belongs to window `tick[i]`. Windows without a complete row are left out of both sides."""
    d = data.load(PRIMARY)
    F = np.asarray(F, float).reshape(len(tick), len(cols))
    at = {str(t): i for i, t in enumerate(tick) if np.isfinite(F[i]).all()}
    keep = np.array([str(t) in at for t in d["tick"]])
    X, y, T, mid = d["X"][keep], d["y"][keep], d["T"][keep], d["mid"][keep]
    Z = np.column_stack([X, F[[at[str(t)] for t in d["tick"][keep]]]])
    names, more = d["names"], d["names"] + list(cols)
    P = {k: np.full(len(y), np.nan) for k in ("blend1", "blend1_plus", "price_fv", "price_fv_plus")}
    for a, b in FOLDS:
        tr, te = T < a - 86400, (T >= a) & (T < b)
        if tr.sum() < 1500 or not te.any():
            continue
        P["blend1"][te] = models.predict(models.fit_candidate(X[tr], y[tr], names, threads), X[te], names)
        P["blend1_plus"][te] = models.predict(models.fit_candidate(Z[tr], y[tr], more, threads), Z[te], more)
        for k, c in (("price_fv", models.BASE), ("price_fv_plus", [*models.BASE, *cols])):
            m = models.fit_ridge(Z[tr], y[tr], more, c, 0.02)
            P[k][te] = models.sigmoid(models.ridge_logit(m, Z[te], more))
    q = np.isfinite(P["blend1"])
    y, T, mid, P = y[q], T[q], mid[q], {k: v[q] for k, v in P.items()}
    w = stats.Days(T)
    R = dict(
        idea=idea,
        note=note,
        inputs=list(cols),
        windows_learned_from_at_most=int(keep.sum()),
        windows_scored=int(q.sum()),
        days=len(w.u),
        right={k: 100 * float(stats.correct(v, y).mean()) for k, v in {"kalshi": mid, **P}.items()},
        error={k: float(stats.brier(v, y).mean()) for k, v in {"kalshi": mid, **P}.items()},
        full_against_blend1=_versus(P["blend1"], P["blend1_plus"], y, w),
        full_against_kalshi=_versus(mid, P["blend1_plus"], y, w),
        small_against_price_fv=_versus(P["price_fv"], P["price_fv_plus"], y, w),
        small_against_kalshi=_versus(mid, P["price_fv_plus"], y, w),
    )
    ok = lambda v: (  # noqa: E731
        R["full_against_blend1"][f"error_range_{v}"][1] < 0
        and R["full_against_kalshi"][f"error_range_{v}"][1] < 0
        and R["full_against_blend1"]["points"] >= 0
    )
    R["verdict"] = "goes on" if ok("99.3") else "lead" if ok("95") else "ends"
    if save:
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{idea}.json").write_text(json.dumps(R, indent=1) + "\n")
        np.savez_compressed(OUT / f"{idea}.npz", tick=d["tick"][keep][q], T=T, y=y, mid=mid, **P)
    return R


if __name__ == "__main__":
    # The test of the test: noise must not help, and a peek at the answer must.
    d = data.load(PRIMARY)
    g = np.random.default_rng(7)
    for name, col in (("noise", g.normal(size=len(d["y"]))), ("peek", d["y"] + g.normal(size=len(d["y"])) * 3)):
        r = evaluate("selftest_" + name, d["tick"], col[:, None], [name], threads=3, save=False)
        print(name, r["windows_scored"], {k: round(v, 2) for k, v in r["right"].items()}, r["full_against_blend1"], r["verdict"])
