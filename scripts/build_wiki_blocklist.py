"""Freeze the second-brain wiki's strategy statuses into a dated blocklist snapshot.

The bot never reads live wiki pages. This script reads them once, on request, and writes a
JSON file that the bot (and the lab) load instead. A strategy is blocked only when its page
has `status: failed` AND links at least one T1 test file (bot/raw/backtests/...) that exists.
The wiki can only take a strategy out; it never picks a side, a size or a weight.

    .venv/bin/python scripts/build_wiki_blocklist.py \
        --vault /path/to/second-brain --out config/wiki_blocklist/2026-12-18.json

Names: a wiki page names its lab strategy id in backticks in its first heading
(`# Fair Value Gaps (FVG) (`fvg`)`), and that id is used as is for the lab. This bot's own
strategy ids come only from config/wiki_blocklist/strategy_map.json, written by hand.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

T1_DIR = "bot/raw/backtests"
_FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.S)
_H1_ID = re.compile(r"^# .*\(`([a-z0-9_]+)`\)\s*$", re.M)
_LINK = re.compile(r"\[\[(" + re.escape(T1_DIR) + r"/[^\]|#]+)")


def read_page(path: Path, vault: Path) -> dict:
    raw = path.read_bytes()
    text = raw.decode("utf-8")
    front = {}
    m = _FRONT.match(text)
    if m:
        for line in m.group(1).splitlines():
            key, _, val = line.partition(":")
            front[key.strip()] = val.strip()
    code = _H1_ID.search(text)
    t1 = []
    for link in sorted(set(_LINK.findall(text))):
        hit = next((p for p in (vault / link, vault / f"{link}.md") if p.is_file()), None)
        if hit is not None:
            t1.append(str(hit.relative_to(vault)))
    status = front.get("status", "")
    return {
        "status": status,
        "updated": front.get("updated", ""),
        "lab_id": code.group(1) if code else None,
        "t1_files": t1,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "blocked": status == "failed" and bool(t1),
    }


def build(vault: Path, bot_map: dict[str, list[str]], snapshot_date: str) -> dict:
    pages = {
        p.stem: read_page(p, vault)
        for p in sorted((vault / "bot/wiki/strategies").glob("*.md"))
    }
    blocked = {k: v for k, v in pages.items() if v["blocked"]}
    lab = sorted({v["lab_id"] for v in blocked.values() if v["lab_id"]})
    bot = sorted({sid for k in blocked for sid in bot_map.get(k, [])})
    for slug, page in pages.items():
        page["bot_ids"] = list(bot_map.get(slug, []))
    return {
        "snapshot_date": snapshot_date,
        "built_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rule": "blocked = status 'failed' and at least one linked T1 file that exists",
        "blocked": {"lab": lab, "bot": bot},
        "failed_without_code_id": sorted(
            k for k, v in blocked.items() if not v["lab_id"] and not bot_map.get(k)
        ),
        "pages": pages,
    }


def main() -> None:
    here = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--vault", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--map", type=Path, default=here / "config/wiki_blocklist/strategy_map.json")
    ap.add_argument("--date", default=date.today().isoformat())
    args = ap.parse_args()
    if args.out.exists():
        raise SystemExit(f"{args.out} exists. Snapshots are frozen: write a new dated file.")
    bot_map = json.loads(args.map.read_text())["bot"]
    snap = build(args.vault, bot_map, args.date)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(snap, indent=1, sort_keys=True) + "\n")
    print(f"{args.out}: {len(snap['pages'])} pages, blocked lab={snap['blocked']['lab']} bot={snap['blocked']['bot']}")


if __name__ == "__main__":
    main()
