"""The forecasts the running bot saved itself, Dec 17 to 28 2026. The file holds the owner's own log and is not in the repository."""

from __future__ import annotations

import gzip
import json

from .paths import DATA, MARKS


def saved_forecasts() -> dict[int, dict[str, tuple[float, float]]]:
    out: dict[int, dict] = {m: {} for m in MARKS}
    f = DATA / "ex/bot_checkpoints.jsonl.gz"
    if f.exists():
        for line in gzip.open(f, "rt"):
            r = json.loads(line)
            if r["cp"] in out and 0 <= r["left"] - 60 * r["cp"] <= 20 and r.get("p") is not None:
                out[r["cp"]][r["ticker"]] = (float(r["p"]), float(r["implied"]))
    return out
