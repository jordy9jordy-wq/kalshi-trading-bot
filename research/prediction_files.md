# The files of forecasts

Made by `python -m research.lab.records`. A hash is the SHA-256 of the file as it lies here.

| File | What | Rows | Hash |
|---|---|---|---|
| `baseline_window_predictions.csv.gz` | the replayed old bot, one row per window, 10 minutes left | 5,442 | `41eac80b359f6e96b473b57679a35a5f2e518cab8d81583b002db7d4be94dda0` |
| `candidate_window_predictions.csv.gz` | the new forecast, six rows per window: 12, 10, 7, 5, 3 and 1 minutes left | 138,035 | `612ab4a679dca438af6a98e89926d10c5b3a4bbfed7295a0ffd38b41b4e632c4` |
| `paired_window_results.csv.gz` | both on the same windows, 10 minutes left, building period and unseen | 5,442 | `fcfc2d3f200992185e35422ca258ac2516fbf03c506019a056cf1f10be15514a` |
| `results_data/paired_windows.csv.gz` | the 3,963 unseen windows of the main result, written by the opening itself | 3,963 | `f16bcd336e7b4d5edc6c7c1c4a0d46ef6c8df19251c95b0889d16bfb7b1a1e35` |

| Column | What it is |
|---|---|
| `period` | `older` = building period, each month by a model that knew only earlier ones; `unseen` = Sep to Dec 2026, opened once |
| `ticker` | Kalshi's own name of the window |
| `decision_ts` | the second the forecast was made for, UTC. Only data up to it was used |
| `minutes_left`, `mark_minutes_left` | minutes until the window ends |
| `p_yes_new`, `p_yes_old_bot` | the chance of YES each one named, 0 to 1. At 0.5 or more it counts as YES |
| `p_yes_own_signals_only` | the old bot before it is pulled to Kalshi's price |
| `kalshi_mid`, `yes_bid`, `yes_ask` | Kalshi's quote at that second, in dollars; mid is the middle |
| `settled_yes` | 1 when Kalshi settled YES |
| `old_right`, `new_right` | 1 when the named side won |

The settlement rule and the locked inputs are in `baseline_manifest.json`. The bot's own saved forecasts are private and are not here: only their totals are, in `holdout_report.md`.
