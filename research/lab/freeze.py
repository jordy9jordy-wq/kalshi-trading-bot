"""Fit the chosen model once on all older windows, for every mark, and lock files and hashes. Run and commit this BEFORE holdout.py."""

from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np

from . import data, models
from .paths import DATA, MARKS, MODELS, PRIMARY, RESEARCH, SPLIT

ROOT = RESEARCH.parent
OLD_BOT = [
    "src/model/predict.py",
    "src/features/feature_engine.py",
    "src/features/indicators.py",
    "config/settings.yaml",
]
CODE = ["paths.py", "models.py", "data.py", "stats.py", "money.py", "features.py", "incumbent.py", "replay.py", "saved.py", "holdout.py", "reports.py"]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def model_path(mark: int) -> Path:
    return MODELS / "blend-1" / f"mark_{mark:02d}.json.gz"


def load_model(mark: int) -> dict:
    return json.loads(gzip.decompress(model_path(mark).read_bytes()))


def main() -> None:
    files = {}
    for m in MARKS:
        d = data.load(m)
        c = models.fit_candidate(d["X"], d["y"], d["names"], 1) | dict(mark=m, trained_to=int(d["close"].max()))
        model_path(m).parent.mkdir(parents=True, exist_ok=True)
        model_path(m).write_bytes(gzip.compress(json.dumps(c).encode(), 9, mtime=0))
        assert np.array_equal(
            models.predict(load_model(m), d["X"][:500], d["names"]), models.predict(c, d["X"][:500], d["names"])
        )
        files[str(model_path(m).relative_to(ROOT))] = sha(model_path(m))
        print("frozen", m, "trained on", len(d["y"]), "windows")
    git = lambda *a: subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()  # noqa: E731
    man = dict(
        frozen_at=dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        protocol_sha256=sha(RESEARCH / "evaluation_protocol.md"),
        split=dict(older_until_close=SPLIT, primary_mark_minutes_left=PRIMARY),
        baseline=dict(
            id="heuristic_v2",
            commit="338b66b",
            files={
                f: git("rev-parse", f"338b66b:{f}")
                for f in OLD_BOT
                if subprocess.run(["git", "cat-file", "-e", f"338b66b:{f}"], cwd=ROOT, capture_output=True).returncode
                == 0
            },
        ),
        challenger=dict(id="blend-1", trained_on="all windows closing Mar 19 to Aug 31 2026", files=files),
        code={f"research/lab/{f}": sha(RESEARCH / "lab" / f) for f in CODE},
        data={f: sha(DATA / f) for f in ["ho10.json", *[f"out/feat_{m}.npz" for m in MARKS]]},
        paired_draw="first 4,000 entries of ho10.json (shuffled with seed 20261231 before any result was read)",
    )
    (RESEARCH / "baseline_manifest.json").write_text(json.dumps(man, indent=1) + "\n")


if __name__ == "__main__":
    main()
