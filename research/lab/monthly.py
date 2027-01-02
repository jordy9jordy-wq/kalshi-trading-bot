"""Learn again every month, or once and never again? May to August 2026, older windows only. python -m research.lab.monthly"""

from __future__ import annotations

import json

import numpy as np

from . import data, models, stats
from .paths import DATA, PRIMARY, RESULTS
from .walk import FOLDS


def main() -> None:
    d, w = data.load(PRIMARY), np.load(DATA / f"out/walk_{PRIMARY}.npz")
    learn, test = d["T"] < FOLDS[0][0] - 86400, (d["T"] >= FOLDS[0][0]) & (d["T"] < FOLDS[-1][1])
    if not np.array_equal(d["tick"][test], w["tick"]):
        raise SystemExit("walk_10.npz holds other windows")
    once = models.predict(models.fit_candidate(d["X"][learn], d["y"][learn], d["names"], 2), d["X"][test], d["names"])
    r = stats.compare(once, w["p"], w["y"], w["T"])
    (RESULTS / "monthly.json").write_text(json.dumps(r, indent=1) + "\n")
    print("monthly against once, error in ten-thousandths:", round(1e4 * r["brier_diff"], 2), np.round(1e4 * np.array(r["brier_range"]), 2))


if __name__ == "__main__":
    main()
