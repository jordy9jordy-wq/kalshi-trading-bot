"""Last lock before the one look: writes the hashes of the finished replay, the answers, the test code and the rules into the manifest.
The model files must be the ones already locked. Reads no result. Commit afterwards. python -m research.lab.seal"""

from __future__ import annotations

import datetime as dt
import json

from . import holdout
from .freeze import CODE, ROOT, sha
from .paths import DATA, RESEARCH


def main() -> None:
    if holdout.OUT.exists() or holdout.MARK.exists():
        raise SystemExit("already opened")
    f = RESEARCH / "baseline_manifest.json"
    man = json.loads(f.read_text())
    for k, h in {**{ROOT / n: h for n, h in man["challenger"]["files"].items()}, **{DATA / n: h for n, h in man["data"].items() if n not in holdout.SEALED}}.items():
        if sha(k) != h:
            raise SystemExit(f"changed since the model was locked: {k}")
    done, inside = holdout.replayed_share()
    man["sealed_at"] = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    man["sealed_note"] = "Model files and inputs are the ones locked at frozen_at. Test code, old-bot replay, answers and dated notes were locked at sealed_at, before the unseen windows were opened."
    man["code"] = {f"research/lab/{n}": sha(RESEARCH / "lab" / n) for n in CODE}
    man["data"] |= {n: sha(DATA / n) for n in holdout.SEALED}
    man["protocol_sha256"] = sha(RESEARCH / "evaluation_protocol.md")
    man["replayed_windows"] = dict(drawn_inside_the_data=inside, replayed=done)
    f.write_text(json.dumps(man, indent=1) + "\n")
    print("sealed:", done, "of", inside, "drawn windows replayed")


if __name__ == "__main__":
    main()
