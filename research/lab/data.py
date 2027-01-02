"""Inputs, results and quotes for one minutes-left mark. The unseen windows' results stay shut unless holdout.py opens them."""

from __future__ import annotations

import sqlite3
from functools import cache

import numpy as np

from .paths import DATA, SPLIT


@cache
def results() -> dict[str, str]:
    with sqlite3.connect(DATA / "raw/k.db") as q:
        return dict(q.execute("select ticker, result from m"))


def load(mark: int, part: str = "older", _open: object = None) -> dict:
    z = np.load(DATA / f"out/feat_{mark}.npz")
    d = {k: z[k] for k in z.files}
    names = [str(n) for n in d.pop("names")]
    keep = d["close"] <= SPLIT if part == "older" else d["close"] > SPLIT
    d = {k: v[keep] for k, v in d.items()} | dict(names=names)
    d["X"] = d["X"].astype(float)
    if part == "older" or _open == "holdout.py":
        r = results()
        d["y"] = np.array([r[t] == "yes" for t in d["tick"]], float)
    return d


def quotes_later(d: dict, seconds: int = 60) -> tuple[np.ndarray, np.ndarray]:
    """Kalshi's best bid and ask `seconds` after the decision, for the stress test."""
    with sqlite3.connect(DATA / "raw/k.db") as q:
        o = [
            q.execute("select bc, ac from k where ticker=? and end_ts=?", (str(t), int(T) + seconds)).fetchone()
            or (None, None)
            for t, T in zip(d["tick"], d["T"], strict=True)
        ]
    a = np.array(o, float)
    return a[:, 0], a[:, 1]
