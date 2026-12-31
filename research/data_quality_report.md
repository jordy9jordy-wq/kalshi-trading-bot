# The data, and what is wrong with it

Times are UTC in the files and US Central on the page. Full numbers: `results_data/data_quality.json`, `label_audit.csv`, `results_data/timing_check.json`.

| Data | From | Covers | Used for |
|---|---|---|---|
| Kalshi markets and results | Kalshi's public API | Dec 10 2025 to Dec 31 2026, 36,099 windows | truth, line, final number |
| Kalshi one-minute quotes | same | Mar 19 to Dec 29 2026 | price to beat, what a buy costs |
| Bitcoin per second (Binance) | data.binance.vision, trades | Mar 15 to Dec 29 2026 | distance, speed, buyers against sellers |
| Ten coins per minute, futures premium, funding, open positions, coarse futures book | data.binance.vision | same | other inputs |
| Coinbase trades | Coinbase's public API | the replayed windows | the old bot's own food |
| Settlement index, recorded by us | own recorder | Dec 2026, 683 averages | check of the answer key |
| The bot's saved forecasts | its own database | Dec 17 to 28 2026 | check of the replay |

## The answer key
- Truth is always **Kalshi's settled result**, never a candle.
- The rule is: average of the 60 index readings before the close, against the same average before the open. A tie is YES.
- Kalshi's results agree with its own numbers in 27,149 of 27,150 windows. The one exception has a broken line in Kalshi's data (`KXBTC15M-26APR131115-15`, line 7.24).
- Our own recording of the index gives the same average within a cent in 683 of 683 cases, and the same result in 649 of 649 windows.
- **A normal candle is a bad answer key**: it names the wrong winner in 1,758 of 27,159 windows (6.5%). Even the right average on Binance is wrong in 1.6%.
- The current bot already reads Kalshi's result, so this does not raise its score. It matters for anyone training on candles.

## Missing and odd
- With 10 minutes left 15,667 of 15,679 older windows are usable, and 11,383 of 11,501 later ones. 117 of the 118 missing are Dec 30 and 31, after the data ends.
- No second is missing in the per-second file. Seconds without a trade keep the last price.
- Spread is one cent in 91% of the older windows and 99.9% of the later ones.
- Kalshi's quote is the last one of its minute, so the bot's saved Kalshi price and ours differ a little.

## Can an input see the future?
Checked by breaking the data on purpose: everything after a chosen second was replaced by nonsense and the inputs were built again.
Result: see `results_data/timing_check.json`. Windows that decide at or before that second must not change at all; later ones must.
Open positions are used only 5 minutes after their time stamp.

## Not to be had
| Wanted | Why not | What it blocks |
|---|---|---|
| Kalshi's order book with sizes, second by second | Kalshi gives it live only | walls that refill, queue place, how many contracts were really there |
| The settlement index per second for all months | needs a signed-in, metered feed | exact distance to the line; Binance stands in for it |
| Single forced sales on futures | no free history | the liquidation idea from the videos |
| Full exchange order books | no free history | DeepLOB |

## How to get it again
Set `LAB_DATA` to an empty folder and `LAB_SHARED` to the folder with the one-minute file, then:
`fetch_binance`, `build_seconds`, `fetch_eth`, `fetch_coinbase`, `features`, `walk`, `ladder`, `search`, `permute`, `freeze`, `replay`, `holdout`.
Each is `python -m research.lab.NAME`. Random numbers start from fixed seeds.
