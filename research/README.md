# Research: is a new forecast better than the bot's own?

**Answer: yes against the old bot, no against Kalshi's price.** On 3,963 unseen windows, 10 minutes left, the new forecast was right 70.1% and the old bot 66.7%:
5.2% more right calls (3.6 to 6.8), short of the 8% goal. Kalshi's own price was right 70.0%. No profit after fees on paper.

Two things to know about that 5.2%. The old bot was **replayed**, because it only ran from Dec 17 2026. And it said exactly 50% in 11.5% of the windows, which counts as YES:
give it Kalshi's side there and the gain is 1.2% (0.1 to 2.3).

Start with `client_decision_packet.md` (what we found) and the Research page. Nothing here trades.
Round two (Dec 31) also put the findings into a second strategy for the bot: `strategy_two.md`. It is new code in `src/` with its own settings file, it is off, and it can only trade on paper. The old strategy is unchanged.

| File | What it holds |
|---|---|
| `evaluation_protocol.md`, `baseline_manifest.json` | the rules and the locked files, both committed before the unseen windows were opened |
| `holdout_report.md`, `shadow_report.md` | the one look at the unseen windows, and the count on new ones |
| `repository_audit.md`, `data_quality_report.md`, `label_audit.csv` | how the current bot works, what the data is worth, whether the answer key is right |
| `source_registry.csv`, `sources/` | every video and paper: what it says, what we did with it |
| `experiment_registry.csv` | everything tried, failures too |
| `model_comparison.csv`, `strategy_ablation.csv`, `calibration.csv`, `regime_metrics.csv`, `execution_stress.csv`, `permutation.json` | the numbers behind the page |
| `*_window_predictions.csv.gz`, `paired_window_results.csv.gz` | the forecasts, window by window. `prediction_files.md` has their columns and hashes |
| `results_data/` | the raw result files behind every number. `followup.json` holds what the reviewers asked for after the opening |
| `independent_audit.md` | what separate reviewers found, and what was done |
| `lab/` | the code, `python -m research.lab` lists the commands |
| `page/` | the Research page: three results first, and a click on anything opens it over the whole page. It reads `data/`, made by `python -m research.lab export page/data`. `focus.js` does the opening, `more.js` holds what opens, `windows.js` the calendar of windows |

Look at the page: `python -m research.lab export research/page/data && python -m http.server -d research/page 8765`, then open http://127.0.0.1:8765.
That command needs the downloaded market data, which is too big for this repository: set `LAB_DATA` to its folder (default `/home/user/lab`). `data_quality_report.md` says how to
load it again. Python 3.13 with numpy 2.5.5, lightgbm 4.7.0, scikit-learn 1.10.0, scipy 1.18.1 and pandas 3.1.2. Paths that start with `out/` in the lists are inside that folder. The tests run without it.

What was **not** done: the old bot's trading strategies (directional, market making) were not taken apart one by one, because nobody saved the order book of every moment. Only its forecast and its 18 signals were.
