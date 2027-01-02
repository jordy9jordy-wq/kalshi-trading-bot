# What the current bot does (read Dec 31 2026, commit `338b66b`)

Marked **seen** (read in the code or measured), **inferred** (follows from the code, not measured) or **missing**.
Nothing in `src/` or `config/` was changed by this research.

## The parts
| Part | Where | State |
|---|---|---|
| Entry point | `src/bot.py`, five loops: strategy (4 s), market scan, positions (10 s), health (60 s), time profile | seen |
| Prices | Coinbase trades (main), Kraken (second), Bybit futures, Chainlink, Kalshi socket and REST | seen |
| Inputs | `src/features/feature_engine.py`, 37 numbers | seen |
| Forecast | `src/model/predict.py`, `HeuristicModel`, "heuristic_v2", 18 weighted signals. No fitted model is in use | seen |
| Decision | `signal_combiner.py`, `edge_detector.py`, `position_sizer.py`, `risk_manager.py` | seen |
| Records | SQLite: predictions, trades, outcomes, ticks. Every forecast is saved, not only the trades | seen |
| Learning | `scripts/learn_from_outcomes.py` can fit weights and a calibrator. Both fits were rejected on later windows, so they are off | seen |
| Dashboard | `src/dashboard/server.py` | seen |
| Live orders | `kalshi_client.py` still calls Kalshi's old order addresses, so live mode can not place an order | seen |

## Strategies in the settings file
| Strategy | Setting | Could it trade under the 50 cent rule? |
|---|---|---|
| Directional | on (off for ETH unless Bitcoin leads) | yes, 40 to 50 cents |
| Market making | on | yes |
| Settlement ride | on | no: it needs a leader above 50 cents |
| Certainty scalp | on | no: it needs a leader far above 50 cents |
| Trend continuation | off since Dec 23 2026, lost on paper | off |
| FOMO | off | off |
| Averager | off | off |

So two of the strategies that are on do any trading.

## How the forecast is made, and what we found
1. Eighteen signals between -1 and 1 are weighted and added. Momentum has 0.38, chart indicators 0.18, snap back and time decay 0.10 each.
2. Fewer than three active signals, or signals that disagree, and the sum shrinks. A result within 3 points of 50% becomes **exactly 50%**.
3. An exponential average smooths it. Then it is pulled 35 to 40% of the way to Kalshi's price.

| Finding | How sure |
|---|---|
| The "30 minute" look-back is the last 3,600 trades. In late December that was about 5 minutes (middle value 5.4, 541 windows), from March to August about 11 | measured |
| With 10 minutes left the bot's own signals say nothing in more than half of all windows. What is left is Kalshi's price or a plain 50% | measured, 5,479 windows: an opinion of its own in 45% |
| A plain 50% is counted as YES by the rule. That is a fixed habit, not a forecast | seen |
| Momentum is right 74.8% of the time when it speaks on the building period and 72.5% on the unseen windows. That is mostly the distance the price already moved, which Kalshi's price also holds | measured |
| Chart indicators (weight 0.18) are right 50% of the time. Straight-or-choppy path was right 30% of the time | measured, building period and unseen months |
| Taking the chart indicators out gives 1.8 more right calls in every 100 windows, mostly because fewer answers are exactly 50%. Once those answers take Kalshi's side, it adds only 0.2 (-0.6 to +0.9), not shown. Taking momentum out does about the same (+2.0) for the same reason | measured on unseen months, `results_data/followup.json` |
| `settlement_bias` has weight 0 and `btc_beta` does nothing for Bitcoin itself | seen |
| Momentum counts five times inside one signal, and again in indicators, path and time decay. These are not separate votes | seen |
| The chance it names is too close to 50%. It is not a calibrated chance | measured |

## Gates before an order
Entry price at most 50 cents and at least 40 cents, spot price at most 20 seconds old, edge 3 to 12%, spread, zone, phase, quiet hours,
an eighth of Kelly for `directional`, daily loss, losses in a row, exposure, one waiting entry per side. The strategy scorecard can halve or stop a strategy that loses.

## Was the comparison fair to it?
- The bot saved its forecasts only from Dec 17 to 28 2026. For the earlier months it was **replayed** on every Coinbase trade it would have received.
- The replay equals the bot's own code on made-up prices (`tests/test_research_lab.py`, below 0.0001). On 1,348 older windows with real trades it differs by more
  than that in 1.7% and names another side in 2 windows: the bot keeps old indicator values when the last price and the number of prices did not change.
- On 541 windows with a saved forecast, the replay from public data picks the same side 84.8% of the time and is right equally often (69.1% both). With 82 windows
  called differently, it could still be about 3 points better or worse than the real bot. No sign of that was found.
- The money replay buys whenever the forecast beats price plus fee. The real bot also wants a price of 40 to 50 cents and an edge of 3 to 12%: only 335 of 1,785 replayed buys fit the price rule. The replay judges the forecast, not the bot's trading.
- The running bot cut the Chainlink weight in wild hours and could use weights by time of day (they never loaded). Neither is in the replay. Both make it slightly worse on older
  windows, so leaving them out is kind to it.
- Not in the replay, because no history exists: eight of the 18 signals (Kalshi's order flow, Kraken gap, taker flow, Chainlink, predicted funding, liquidations, funding gap, liquidation ratio). Together they carry 0.145 of the weight.
- Its weights were set by hand by earlier authors. Which months they looked at is **missing**. No fitted part was trained on the unseen windows.

## Where things run
The repository is the bot. The terminal the owner looks at is a different program, and the Research Results page is a page of that terminal:
only files, no orders, no keys, no new program.
