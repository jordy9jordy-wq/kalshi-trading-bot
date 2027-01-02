"""How long does one forecast take? The model part only, one window at a time. python -m research.lab.latency"""

from __future__ import annotations

import json
import time

import numpy as np

from . import data, models
from .freeze import load_model
from .paths import MARKS, RESULTS


def main(n: int = 1000) -> None:
    R = {}
    for m in MARKS:
        d, c = data.load(m), load_model(m)
        models.predict(c, d["X"][:1], d["names"])
        t = []
        for i in range(n):
            a = time.perf_counter()
            models.predict(c, d["X"][i: i + 1], d["names"])
            t.append(1000 * (time.perf_counter() - a))
        R[m] = dict(n=n, middle_ms=round(float(np.median(t)), 2), p95_ms=round(float(np.percentile(t, 95)), 2))
    (RESULTS / "latency.json").write_text(json.dumps(dict(what="model part of one forecast, older windows, one core", marks=R), indent=1) + "\n")
    print(R)


if __name__ == "__main__":
    main()
