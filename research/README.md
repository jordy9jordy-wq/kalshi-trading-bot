# Research: is a new forecast better than the bot's own?

**Answer: yes against the old bot, no against Kalshi's price.** On 3,963 unseen windows, 10 minutes left, the new forecast was right 70.1% and the old bot 66.7%:
5.2% more right calls (3.6 to 6.8), short of the 8% goal. Kalshi's own price was right 70.0%. No profit after fees on paper.

Start with `client_decision_packet.md` (what we found) and the Research page. Nothing here trades, and nothing in `src/` or `config/` was changed.

| File | What it holds |
|---|---|
| `evaluation_protocol.md`, `baseline_manifest.json` | the rules and the locked files, both committed before the unseen windows were opened |
| `holdout_report.md`, `shadow_report.md` | the one look at the unseen windows, and the count on new ones |
| `repository_audit.md`, `data_quality_report.md`, `label_audit.csv` | how the current bot works, what the data is worth, whether the answer key is right |
| `source_registry.csv`, `sources/` | every video and paper: what it says, what we did with it |
| `experiment_registry.csv` | everything tried, failures too |
| `model_comparison.csv`, `strategy_ablation.csv`, `calibration.csv`, `regime_metrics.csv`, `execution_stress.csv`, `permutation.json` | the numbers behind the page |
| `*_window_predictions.csv.gz`, `paired_window_results.csv.gz` | one row per window |
| `independent_audit.md` | what separate reviewers found, and what was done |
| `lab/` | the code, `python -m research.lab` lists the commands |
| `page/` | the Research page: five static files that read `data/`, made by `python -m research.lab export page/data` |

Look at the page: `python -m research.lab export research/page/data && python -m http.server -d research/page 8765`, then open http://127.0.0.1:8765.
