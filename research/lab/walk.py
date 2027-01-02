"""Older windows only: each month May to August is forecast by a candidate trained on everything up to one day before it."""

from __future__ import annotations

import datetime as dt
import json

import numpy as np

from . import data, models, stats
from .paths import DATA, MARKS


def month(k: int, year: int = 2026) -> int:
    return int(dt.datetime(year, k, 1, tzinfo=dt.UTC).timestamp())


FOLDS = [(month(k), month(k + 1)) for k in (5, 6, 7, 8)]


def run(mark: int, threads: int = 1) -> dict:
    d = data.load(mark)
    p = np.full(len(d["y"]), np.nan)
    for a, b in FOLDS:
        tr, te = d["T"] < a - 86400, (d["T"] >= a) & (d["T"] < b)
        p[te] = models.predict(
            models.fit_candidate(d["X"][tr], d["y"][tr], d["names"], threads), d["X"][te], d["names"]
        )
    q = np.isfinite(p)
    o = {k: d[k][q] for k in ("tick", "T", "close", "bid", "ask", "mid", "y")} | dict(p=p[q])
    np.savez_compressed(DATA / f"out/walk_{mark}.npz", **o)
    return o


if __name__ == "__main__":
    R = {}
    for m in MARKS:
        o = run(m)
        R[m] = c = stats.compare(o["mid"], o["p"], o["y"], o["T"], draws=2000)
        print(
            f"{m:2d} min left n {c['n']} Kalshi {100 * c['acc_old']:.2f}% new {100 * c['acc_new']:.2f}% points {c['points']:+.2f} "
            f"{np.round(c['points_range'], 2)} Brier {c['brier_old']:.5f} -> {c['brier_new']:.5f} diff e-4 "
            f"{1e4 * c['brier_diff']:+.1f} {np.round(1e4 * np.array(c['brier_range']), 1)}",
            flush=True,
        )
    (DATA / "walk.json").write_text(json.dumps(R))
