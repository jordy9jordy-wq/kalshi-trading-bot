# The one look at the unseen windows

**PARTIAL IMPROVEMENT. +5.2% more right calls than the old bot, short of the 8% goal; +1.2% (+0.1 to +2.3) when its exact 50% calls are given Kalshi's side.**

Opened once, 2026-12-31 08:03 UTC, with the files locked in commit `48ed254`. Old bot: heuristic_v2. New forecast: blend-1.
3,963 windows: 4,000 were drawn, 3,963 of them lie inside the data, the old bot could be replayed on 4,000. From Aug 31 2026 to Dec 29 2026, 10 minutes left. This is a replay, no order was placed.

| Gate, fixed before opening | Measured | Passed |
|---|---|---|
| At least 8% more right calls than the old bot, whole range above zero | +5.2% (+3.6 to +6.8) | **no** |
| The same, with the old bot's exact 50% calls given Kalshi's side (kindest reading) | +1.2% (+0.1 to +2.3) | **no** |
| Covers at least 95% of the windows the old bot covers | 99.1% | yes |
| Its chances are not worse (Brier and log loss) | Brier -240.5, log loss -584.9 (ten-thousandths, below zero is better) | yes |
| Better chances than Kalshi's price | -0.8 (-5.0 to +3.4) ten-thousandths | **no** |
| Money per window not worse than the old bot, also when the old bot buys only with an opinion | -0.85 against -1.61 and -1.23 cents | yes |
| A profit after fees, whole range above zero | -0.85 cents a window (-1.69 to -0.03) | **no** |

## Right calls on the same windows
| Reading | Windows | Old bot | New | Points (95% range) | More right calls |
|---|---|---|---|---|---|
| **Main rule: exactly 50% counts as YES** | 3,963 | 66.7% | 70.1% | +3.5 (+2.4 to +4.5) | +5.2% (+3.6 to +6.8) |
| Exactly 50% counts as half right | 3,963 | 66.8% | 70.1% | +3.4 (+2.4 to +4.3) | +5.1% (+3.6 to +6.5) |
| Exactly 50% takes Kalshi's side (kindest to the old bot) | 3,963 | 69.3% | 70.1% | +0.8 (+0.0 to +1.6) | +1.2% (+0.1 to +2.3) |
| Main rule, 3-day blocks | 3,963 | 66.7% | 70.1% | +3.5 (+2.4 to +4.6) | +5.2% (+3.6 to +6.9) |
| New forecast learned again every month (second reading) | 3,963 | 66.7% | 70.2% | +3.6 (+2.5 to +4.6) | +5.4% (+3.8 to +7.0) |

Both right 2,480, only the new one 300, only the old bot 162, both wrong 1,021. Exact test on the windows they judged differently: p = 1.4e-10.
The old bot said exactly 50% in 11.5% of the windows. Wrong calls: -10.4%.
Brier 0.2192 to 0.1952, log loss 0.6299 to 0.5714, YES and NO weighed the same 66.8% to 70.2%.
With the days drawn again 10,000 times, the gain was 8% or more in 0% of the draws and 10% or more in 0%.

## Against the forecasts the running bot saved itself
Dec 17 to 28 2026, 541 windows. This is the bot as it ran, not the replay.

| Reading | Windows | Old bot, saved | New | Points (95% range) | More right calls |
|---|---|---|---|---|---|
| Main rule | 541 | 69.1% | 71.3% | +2.2 (-0.4 to +5.1) | +3.2% (-0.6 to +7.5) |
| Exactly 50% takes Kalshi's side | 541 | 71.5% | 71.3% | -0.2 (-1.9 to +1.6) | -0.3% (-2.6 to +2.3) |

Kalshi's price was right 71.7% there. The old bot and Kalshi had been scored on these windows before the opening, the new forecast had not.

## Against Kalshi's own price
This is the one that can pay.

| Minutes left | Windows | Kalshi right | New right | Error against Kalshi, ten-thousandths (below zero is better) |
|---|---|---|---|---|
| 12 | 11,383 | 66.46% | 66.39% | -0.3 (-3.7 to +3.2) |
| 10 | 11,383 | 71.00% | 71.05% | -0.8 (-5.0 to +3.4) |
| 7 | 11,383 | 77.39% | 77.24% | +1.1 (-2.8 to +5.0) |
| 5 | 11,383 | 81.28% | 81.28% | +5.0 (+1.5 to +8.7) |
| 3 | 11,383 | 86.23% | 86.04% | +4.7 (+1.6 to +8.0) |
| 1 | 11,383 | 95.09% | 95.06% | -1.1 (-3.7 to +1.6) |

On the replayed windows Kalshi's price was right 70.0%, the new forecast 70.1%, the old bot 66.7%.
Learned again every month: -0.9 (-4.8 to +3.1) against Kalshi on 11,383 windows.

## Money, on paper
One contract, bought at the price a seller asked, fee paid, held to the end. Cents per trade. We can not see how many contracts were on offer, so real fills could be fewer.

| Case | Old bot trades | cents | Old bot, only with an opinion: trades | cents | New trades | cents (95% range) | New, all windows: trades | cents (95% range) |
|---|---|---|---|---|---|---|---|---|
| main | 3,592 | -1.78 | 1,785 | -2.73 | 1,734 | -1.94 (-3.84 to -0.07) | 4,883 | +0.17 (-0.98 to +1.37) |
| one minute later | 3,592 | -1.58 | 1,785 | -2.32 | 1,734 | -2.11 (-3.97 to -0.24) | 4,883 | -0.01 (-1.15 to +1.18) |
| one cent worse | 3,592 | -2.80 | 1,785 | -3.76 | 1,732 | -2.92 (-4.82 to -1.05) | 4,875 | -0.81 (-1.96 to +0.39) |
| two cents margin | 3,250 | -1.71 | 1,596 | -2.20 | 497 | +0.20 (-3.88 to +4.29) | 1,428 | +2.40 (+0.15 to +4.64) |
| 50 cent cap | 3,524 | -1.68 | 1,717 | -2.57 | 272 | -0.40 (-6.13 to +5.40) | 811 | +1.64 (-1.72 to +4.87) |
| fee doubled | 3,288 | -3.02 | 1,614 | -3.52 | 884 | -0.45 (-3.35 to +2.43) | 2,483 | +1.38 (-0.26 to +3.03) |

Main case, replayed windows: old bot -$63.76 (worst fall $66.95), new -$33.68 (worst fall $41.17), fees $21.34.
The running bot buys nothing when its own signals say nothing. "Only with an opinion" counts it that way and is the fairer one.
Difference per window: +0.76 cents (-1.03 to +2.52); against the old bot only with an opinion +0.38 (-0.87 to +1.60).

## Where it is better and where not
Groups were fixed before opening. With this many rows, one or two can look good or bad by luck.

| Group | Windows | Old bot | New | Points (95% range) |
|---|---|---|---|---|
| How wild: calm | 983 | 63.5% | 65.8% | +2.3 (-0.1 to +5.0) |
| How wild: normal | 1,134 | 66.3% | 70.6% | +4.3 (+2.4 to +6.3) |
| How wild: wild | 1,846 | 68.6% | 72.2% | +3.6 (+2.2 to +4.9) |
| Distance from the line: close | 1,773 | 56.5% | 59.4% | +2.9 (+1.1 to +4.8) |
| Distance from the line: middle | 1,886 | 73.4% | 76.5% | +3.0 (+2.0 to +4.1) |
| Distance from the line: far | 304 | 84.2% | 93.8% | +9.5 (+6.1 to +13.6) |
| Time of day: Asia | 1,343 | 66.9% | 70.7% | +3.8 (+1.9 to +5.7) |
| Time of day: Europe | 786 | 64.0% | 68.1% | +4.1 (+2.0 to +6.2) |
| Time of day: US | 1,323 | 67.9% | 70.5% | +2.6 (+0.8 to +4.5) |
| Time of day: late | 511 | 66.9% | 70.8% | +3.9 (+1.2 to +6.6) |
| Day: weekday | 2,847 | 67.4% | 71.1% | +3.7 (+2.6 to +4.9) |
| Day: weekend | 1,116 | 64.9% | 67.7% | +2.9 (+0.8 to +4.9) |
| Trend: choppy | 1,577 | 66.8% | 69.1% | +2.2 (+0.7 to +3.7) |
| Trend: mixed | 1,261 | 65.4% | 70.3% | +4.9 (+3.2 to +6.6) |
| Trend: trending | 1,125 | 67.8% | 71.5% | +3.6 (+1.5 to +5.8) |
| Kalshi spread: 1 cent | 3,959 | 66.7% | 70.1% | +3.5 (+2.4 to +4.5) |
| Kalshi spread: wider | 4 | too few | | |
| Other coins: BTC, ETH and SOL agree | 2,135 | 69.9% | 73.9% | +4.0 (+2.6 to +5.4) |
| Other coins: they disagree | 1,828 | 62.9% | 65.8% | +2.9 (+1.4 to +4.4) |
| Month: 2026-09 | 979 | 67.2% | 69.5% | +2.2 (-0.4 to +4.9) |
| Month: 2026-10 | 1,030 | 66.9% | 69.6% | +2.7 (+0.8 to +4.6) |
| Month: 2026-11 | 998 | 67.9% | 71.7% | +3.8 (+2.2 to +5.5) |
| Month: 2026-12 | 956 | 64.5% | 69.8% | +5.2 (+3.6 to +6.9) |

## What to keep in mind
- Other research in this project had opened these months before, for other rules. This model had not been scored on them.
- The luck check used 153 shifts and not the 199 the rules asked for, because the data holds only 153 whole-day shifts. Each shift repeated the 17 models of the ladder, not the 60 random settings, which had found nothing better.
- The old bot was replayed without Kalshi's book sizes, Kraken, Chainlink and liquidations (0.145 of its weight). On 541 saved forecasts the replay from public data named the same side in 84.8% and was right 69.1% against 69.1%. With 82 windows called differently, it could be up to 3 points better or worse than the real one.
- A number on past windows is not a promise. The count on new windows is in `shadow_report.md`.
