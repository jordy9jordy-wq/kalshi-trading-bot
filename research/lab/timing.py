"""Does any input look into the future? Everything after a chosen second is replaced by nonsense, the inputs are built again, and the
windows that decide at or before that second must come out bit for bit the same. python -m research.lab.timing [cuts]"""

from __future__ import annotations

import json
import sys

import numpy as np

from . import features as F
from .paths import DATA, MARKS, RESULTS


def spoil(cut: float, keep: dict) -> None:
    """Nonsense in every source from `cut` on: per-second prices, one-minute prices, futures, open positions, book, Kalshi quotes, results."""
    g = np.random.default_rng(int(cut))
    i = int(cut - F.S0)
    a, b = max(0, i - 20_000), i + 20_000  # only seconds near the cut can matter here
    for n in ("C", "V", "N", "TB", "H", "L"):
        x = keep[n].copy()
        x[i:b] = x[i:b] * g.uniform(0.5, 2, len(x[i:b])) + 1
        setattr(F, n, x)
    F.LC = keep["LC"].copy()
    F.LC[i:b] = np.log(F.C[i:b])
    F.R = keep["R"].copy()
    F.R[a:b] = np.diff(F.LC[a - 1: b])
    r5 = keep["R5"].copy()
    r5[a:b] = F.LC[a:b] - F.LC[a - 5: b - 5]
    for n, x in (("cC", F.C), ("cV", F.V), ("cTB", F.TB), ("cN", F.N), ("cR2", F.R**2), ("cAR", np.abs(F.R)), ("cR52", r5**2 / 5)):
        setattr(F, n, F.cs(x))
    m = F.mt + 60 > cut  # a one-minute bar is known when its minute is over
    noise = lambda x: np.where(m, x * g.uniform(0.5, 2, len(x)) + 1, x)  # noqa: E731
    F.MC = {k: noise(v) for k, v in keep["MC"].items()}
    F.MTB = {k: tuple(noise(x) for x in v) for k, v in keep["MTB"].items()}
    for n in ("PM", "FR", "OI"):
        x = keep[n].copy()
        x[x[:, 0] > cut, 1:] *= 7
        setattr(F, n, x)
    late = F.dt > cut
    F.db_, F.da = np.where(late, keep["db_"] * 5, keep["db_"]), np.where(late, keep["da"] * 3, keep["da"])
    F.K = {k: v if k[1] <= cut else (0.01, 0.02, 0.9, 0.001, 9e9) for k, v in keep["K"].items() if abs(k[1] - cut) < 20_000}
    F.PRV = {c: v if c <= cut else -v for c, v in keep["PRV"].items()}


def main(cuts: int = 24) -> None:
    names = "C V N TB H L LC R R5 MC MTB PM FR OI db_ da K PRV W cs".split()
    keep = {n: getattr(F, n) for n in names}
    true = {m: np.load(DATA / f"out/feat_{m}.npz") for m in MARKS}
    X = {m: z["X"] for m, z in true.items()}
    at = {m: {str(t): i for i, t in enumerate(z["tick"])} for m, z in true.items()}
    got: dict = {}
    F.np = type("np", (), {"__getattr__": lambda s, k: getattr(np, k), "savez_compressed": staticmethod(lambda f, **k: got.update(k))})()
    pick = np.random.default_rng(7).choice(len(keep["W"]) - 400, cuts, replace=False) + 200
    out = []
    for n, j in enumerate(sorted(pick)):
        mark = MARKS[n % len(MARKS)]
        cut = float(keep["W"][j][1] + 900 - 60 * mark)  # exactly the second at which window j decides
        spoil(cut, keep)
        F.W = [w for w in keep["W"] if cut - 7200 <= w[1] + 900 - 60 * mark <= cut + 3600]
        got.clear()
        F.build(mark)
        i = np.array([at[mark][str(t)] for t in got["tick"]])
        before = got["T"] <= cut
        same = (got["X"] == X[mark][i]).all(1)
        out.append(dict(mark=mark, second=int(cut), windows_at_or_before=int(before.sum()), changed_at_or_before=int((~same[before]).sum()), decides_at_the_second=int((got["T"] == cut).sum()),
                        windows_after=int((~before).sum()), changed_after=int((~same[~before]).sum()),
                        inputs_changed=sorted({str(got["names"][k]) for k in np.nonzero((got["X"][before] != X[mark][i][before]).any(0))[0]})))
        print(out[-1], flush=True)
    R = dict(cuts=len(out), windows_checked=sum(r["windows_at_or_before"] for r in out), changed=sum(r["changed_at_or_before"] for r in out),
             later_windows=sum(r["windows_after"] for r in out), later_changed=sum(r["changed_after"] for r in out), detail=out)
    (RESULTS / "timing_check.json").write_text(json.dumps(R, indent=1) + "\n")
    print({k: v for k, v in R.items() if k != "detail"})


if __name__ == "__main__":
    main(*map(int, sys.argv[1:]))
