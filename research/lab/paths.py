"""Where the big data files live. They are too large for git; see research/data_quality_report.md for how each one is fetched."""

from __future__ import annotations

import os
from pathlib import Path

DATA = Path(os.environ.get("LAB_DATA", "/home/user/lab"))
RESEARCH = Path(__file__).resolve().parents[1]
MODELS = RESEARCH / "models"
RESULTS = RESEARCH / "results_data"
SHARED = Path(os.environ.get("LAB_SHARED", "/mnt/project-files/shared-prices"))
MARKS = (12, 10, 7, 5, 3, 1)
PRIMARY = 10
SPLIT = 1788220800  # closes after this second (Sep 1 2026 00:00 UTC) are the unseen windows
