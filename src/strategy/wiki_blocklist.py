"""Failed-strategy blocklist read from a frozen snapshot of the second-brain wiki.

The snapshot is a dated JSON file made by scripts/build_wiki_blocklist.py. It can only stop
a strategy from opening new positions. It never changes a side, a size or a weight, and
sell signals always pass so open positions can still be closed.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class WikiBlocklist:
    snapshot_id: str  # "<snapshot date>:<first 12 hex of the file's sha256>"
    blocked: frozenset[str]

    def split(self, signals: list[T]) -> tuple[list[T], list[T]]:
        """Return (kept, dropped). Only buy signals of a blocked strategy are dropped."""
        kept, dropped = [], []
        for s in signals:
            (dropped if s.action == "buy" and s.signal_type in self.blocked else kept).append(s)
        return kept, dropped


def load_wiki_blocklist(path: str | Path, system: str = "bot") -> WikiBlocklist:
    """Load a snapshot. Raises if the file is missing or malformed: when the flag is on,
    the bot must not start without knowing which strategies are blocked."""
    raw = Path(path).read_bytes()
    snap = json.loads(raw)
    ids = snap["blocked"][system]
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise ValueError(f"{path}: blocked.{system} must be a list of strategy ids")
    return WikiBlocklist(
        snapshot_id=f"{snap['snapshot_date']}:{hashlib.sha256(raw).hexdigest()[:12]}",
        blocked=frozenset(ids),
    )
