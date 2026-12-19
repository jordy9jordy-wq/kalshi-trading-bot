#!/usr/bin/env python3
"""Fit signal weights and a probability calibrator from recorded settlements.

Usage:
    .venv/bin/python scripts/learn_from_outcomes.py [--db data/bot.db]
        [--holdout 0.25] [--min-markets 100] [--prior-markets 200] [--dry-run]

Reads every logged prediction whose market has a recorded yes/no settlement,
fits on the earlier markets, checks on the later ones, and writes:

- data/learned_weights.json  (HeuristicModel signal weights)
- data/calibrator.json       (isotonic probability map)

Each file says whether it was ``accepted`` (beat what the bot does today and the market price alone on
the held-out markets). The bot uses them only when ``learning.use_learned_weights``
/ ``learning.use_calibrator`` are true in config/settings.yaml, and only if
accepted. Restart the bot after refitting.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.model.learning import (  # noqa: E402
    learn,
    load_labeled_predictions,
    save_calibration_map,
    save_learned_weights,
)
from src.model.predict import HeuristicModel  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", default="data/bot.db")
    parser.add_argument("--holdout", type=float, default=0.25,
                        help="Fraction of the latest markets held out for checking")
    parser.add_argument("--min-markets", type=int, default=100,
                        help="Settled markets needed before fitting")
    parser.add_argument("--prior-markets", type=int, default=200,
                        help="Shrink toward built-in weights as if they had this many markets")
    parser.add_argument("--weights-out", default="data/learned_weights.json")
    parser.add_argument("--calibrator-out", default="data/calibrator.json")
    parser.add_argument("--dry-run", action="store_true", help="Report only, write nothing")
    args = parser.parse_args()

    if not Path(args.db).exists():
        print(f"Database not found: {args.db}")
        return 1

    rows = load_labeled_predictions(args.db)
    result = learn(
        rows,
        holdout_fraction=args.holdout,
        min_markets=args.min_markets,
        prior_markets=args.prior_markets,
    )

    print(f"Settled markets with predictions: {result.total_markets} "
          f"({len(rows)} prediction rows, YES rate {result.yes_rate:.1%})")
    if result.train_markets:
        print(f"Fit on {result.train_markets} earlier markets, "
              f"checked on {result.holdout_markets} later ones\n")

    if result.baseline_metrics:
        b = result.baseline_metrics
        print("Later markets, Brier score (lower is better):")
        print(f"  model as logged     {b['logged_model_brier']:.4f}")
        print(f"  market price alone  {b['market_implied_brier']:.4f}")

    if result.weights:
        w = result.weights
        m = result.weights_metrics
        print("\nSignal weights "
              f"({'ACCEPTED' if result.weights_accepted else 'not accepted'}; "
              f"replayed Brier {m.get('holdout_brier_default_weights', 0):.4f} built-in "
              f"vs {m.get('holdout_brier_learned_weights', 0):.4f} learned, "
              f"shrinkage {w['shrinkage']:.2f})")
        defaults = HeuristicModel.default_weights()
        print(f"  {'signal':<20}{'built-in':>10}{'learned':>10}{'coef':>9}")
        for name in sorted(defaults, key=lambda n: -w["weights"][n]):
            coef = w["coefficients"].get(name)
            coef_s = f"{coef:>9.3f}" if coef is not None else f"{'n/a':>9}"
            print(f"  {name:<20}{defaults[name]:>10.3f}{w['weights'][name]:>10.3f}{coef_s}")
        if w["wrong_way_signals"]:
            print(f"  Pointed the wrong way (weight cut): {', '.join(w['wrong_way_signals'])}")
        if w["unchanged_signals"]:
            print(f"  No variation, kept built-in: {', '.join(w['unchanged_signals'])}")

    if result.calibrator_metrics:
        c = result.calibrator_metrics
        print("\nCalibrator "
              f"({'ACCEPTED' if result.calibrator_accepted else 'not accepted'}; "
              f"fitted on {c['fitted_on']}; Brier {c['holdout_brier_uncalibrated']:.4f} "
              f"-> {c['holdout_brier_calibrated']:.4f})")

    if result.reliability:
        print("\nLater markets, model as logged vs what happened:")
        print(f"  {'bucket':<10}{'markets':>9}{'predicted':>11}{'actual':>9}")
        for row in result.reliability:
            print(f"  {row['bin']:<10}{row['markets']:>9.1f}"
                  f"{row['mean_predicted']:>11.3f}{row['actual_yes_rate']:>9.3f}")

    for note in result.notes:
        print(f"\nNote: {note}")

    if args.dry_run:
        print("\nDry run: nothing written.")
        return 0
    save_learned_weights(args.weights_out, result)
    save_calibration_map(args.calibrator_out, result)
    if result.weights or result.calibrator:
        print(f"\nWrote {args.weights_out} and {args.calibrator_out}. "
              "Turn on learning.use_learned_weights / use_calibrator in "
              "config/settings.yaml and restart the bot to use accepted fits.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
