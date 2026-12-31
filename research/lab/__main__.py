"""One door to every step. python -m research.lab COMMAND [arguments]"""

from __future__ import annotations

import runpy
import sys

COMMANDS = {
    "audit": ("audit", "answer key and data checks -> label_audit.csv, results_data/data_quality.json"),
    "timing": ("timing", "does an input look into the future? -> results_data/timing_check.json"),
    "baseline": ("replay", "replay the current bot: LIST.json TRADES_DIR ETH.json OUT.npz"),
    "fidelity": ("fidelity", "replayed bot against its own saved forecasts"),
    "run_experiment": ("ladder", "every group of inputs and model, month by month"),
    "ideas": ("extra", "the extra ideas from the sources and the take-or-skip learner"),
    "search": ("search", "60 random settings"),
    "neural": ("neural", "the small neural net"),
    "walk_forward": ("walk", "the new forecast, month by month"),
    "permutation": ("permute", "the luck check"),
    "ablation": ("ablation", "the old bot's signals one by one: older | unseen"),
    "freeze": ("freeze", "fit once and lock the files. Do this before holdout_once"),
    "monthly": ("monthly", "learn again every month or once: May to August"),
    "seal": ("seal", "lock the finished replay, the answers and the rules. Do this and commit before holdout_once"),
    "holdout_once": ("holdout", "open the unseen windows, one time: --open"),
    "sources": ("sources", "source_registry.csv"),
    "records": ("records", "experiment_registry.csv, permutation.json"),
    "lead": ("lead", "a money lead found after the opening, checked with later prices"),
    "followup": ("followup", "numbers the reviewers asked for after the opening"),
    "latency": ("latency", "how long one forecast takes"),
    "score": ("reports", "all tables and the two reports"),
    "shadow_report": ("shadow", "count the locked forecast on new windows: WORKDIR"),
    "export": ("export", "data files for the page: OUTDIR"),
}


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print("python -m research.lab COMMAND [arguments]\n\n" + "\n".join(f"  {k:15s}{v[1]}" for k, v in COMMANDS.items()))
        raise SystemExit(0 if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help") else 2)
    name = COMMANDS[sys.argv[1]][0]
    sys.argv = [name, *sys.argv[2:]]
    runpy.run_module(f"research.lab.{name}", run_name="__main__")


if __name__ == "__main__":
    main()
