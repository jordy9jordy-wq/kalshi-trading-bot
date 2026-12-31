# Evaluation protocol (frozen before any result on the unseen windows)

Written Dec 31 2026, before any forecast was scored on a window closing after Sep 1 2026 00:00 UTC.
Changes after that moment go into a dated note at the bottom, never into the rules above it.

## The question
Is a new forecast right more often than the current bot's forecast, on the same KXBTC15M windows, at the same second,
using only what was known at that second? And is it right more often than Kalshi's own price? Only the second can pay.

## Fixed definitions
| Item | Rule |
|---|---|
| One case | one KXBTC15M window, one forecast. No window counts twice |
| Decision moment (primary) | 5 minutes after the open, 10 minutes left: `T = open + 300 s` |
| What may be known | trades, quotes and candles complete at or before `T`. Open interest is used only 5 minutes after its stamp |
| Truth | Kalshi's settled result (`result`), never a candle colour |
| Side | YES when the chance of YES is 0.5 or more, else NO. The same rule for every forecast, because Kalshi settles a tie as YES |
| Current bot (A0) | `HeuristicModel` "heuristic_v2" at commit `338b66b`, settings file `config/settings.yaml`, replayed on every Coinbase trade it would have received |
| Second comparison | the bot's own saved forecasts, Dec 17 to 28 2026 (windows with a saved forecast 0 to 20 s before the mark) |
| Third comparison | Kalshi's price: the middle of best YES bid and ask at `T` |
| New forecast (A1) | one frozen candidate, chosen on the older windows only. Its files are hashed in `baseline_manifest.json` before the unseen windows are opened |

## Windows
- Older windows (building): closes Mar 19 to Aug 31 2026. Walk-forward by month: May, June, July, August are each scored by a model trained on everything up to one day before that month.
- Unseen windows (one look): closes from Sep 1 2026 to the last full day of data.
- The current bot has to be replayed trade by trade, so it is replayed on a random draw: the first 4,000 windows of a list shuffled with seed 20261231 before any result was seen. The comparison with Kalshi's price uses all unseen windows.
- A window is left out only if a price is missing at `T` or the spread is above 20 cents. The count is reported.
- Not a fresh period for this market: other research threads opened Sep to Dec 2026 for *other* rules. This candidate has not been scored on it. Only windows after Dec 31 2026 are new for everybody.

## Measures
- `relative uplift = 100 * (A1 - A0) / A0`; also points, and `100 * (A1 - A0) / (1 - A0)`.
- Range: paired, whole days (UTC) drawn with replacement, 10,000 draws, 95%. Checked again with 3-day blocks.
- Also: Brier, log loss, balanced accuracy, both-right / only-new / only-old / both-wrong, reliability bins with counts.
- Other marks (12, 7, 5, 3, 1 minutes left) are reported apart and never mixed with the primary one.
- Groups fixed now: volatility (thirds of the older windows), distance from the line (|z| below 0.5, 0.5 to 1.5, above), session (Asia 0-8, Europe 8-13, US 13-21, late 21-24 UTC), weekday or weekend, trend (path efficiency over 15 minutes, thirds), month.

## What counts as success
| Gate | Pass |
|---|---|
| Target | uplift of at least 8% over A0 and the whole 95% range above zero. Stretch: 10% |
| Coverage | at least 95% of the windows A0 covers |
| Probabilities | Brier and log loss not worse than A0's (upper end of the range below +0.001) |
| Beats Kalshi's price | whole 95% range of the Brier difference below zero. Reported apart from the target |
| Money | net result per window not worse than A0's, and before anyone calls it an edge: whole 95% range above zero after fees |

A ties problem, known in advance: the current bot often has no opinion and says exactly 0.50. Counted as YES by the rule above.
Two other readings are reported beside it: ties count half, and ties take Kalshi's side (kindest to the current bot).
The target is called met only if it is met under the rule above. If it fails under the kindest reading, that is said in the same sentence.

## Money rule (replay, never live)
At `T`: buy YES when `p - ask - fee > 0`, or NO when `(1 - p) - (1 - bid) - fee > 0`; one contract, held to settlement.
Fee `0.07 * price * (1 - price)`. Stress: the quote one minute later; one cent worse; a 2 cent margin; the 50 cent cap (`risk.max_entry_price`).
One-minute quotes show the price but not the size on offer, so this is an upper estimate of fills.

## Search budget and the chance check
- Every model tried is a row in `experiment_registry.csv`, failed ones included.
- Choice between models: lowest pooled walk-forward Brier score. One candidate goes forward.
- Chance check: the non-Kalshi inputs are moved by whole days (at least 7) against prices and results, the complete search is repeated, and the best score of each repeat is kept. At least 199 repeats.

## Expected, written before looking
- The new forecast will be about as accurate as Kalshi's price (within half a point) and will not show a profit after fees.
- It will beat the current bot by 2 to 6 points. Whether that reaches 8% depends mostly on how often the current bot has no opinion.
- With 4,000 windows and about 15% of them called differently, a true gap of 1.7 points is found 4 times in 5.

## What ends it
- The range against A0 touches zero: the candidate is rejected.
- The target is missed: the measured number is reported, and no second candidate is tried on the same windows.

## After this
Forward count on windows opening after the freeze, with the frozen files. No order is placed by any of this. Nothing in `src/` or `config/` changes.

## Notes added later (dated, before the unseen windows were opened)
- Dec 31 2026, before the freeze: two more groups will be reported, Kalshi spread (1 cent, wider) and whether buyers or sellers
  lead at the same time in BTC, ETH and SOL futures. The main question and its gates did not change.
- Dec 31 2026, before the freeze: the bot's own look-back is the last 3,600 trades or 30 minutes, whichever is shorter. Very quiet
  windows with fewer than 3,600 trades are therefore kept in the replay, not dropped.
- Dec 31 2026, before the freeze: a second reading is named in advance, the same recipe trained again at the start of each month.
  It is reported beside the frozen candidate and can not replace it.
- Dec 31 2026: the script that opens the unseen windows was rehearsed on May to August windows only. That rehearsal on 361 older
  windows gave the old bot 64.0% and the new forecast 69.0% (uplift +7.8%, range +2.8 to +13.0).
- Known before opening: on 541 saved forecasts of Dec 17 to 28 the old bot was right 69.1% and Kalshi's price 71.5% at 10 minutes left.
  Those windows lie inside the unseen period. The candidate itself had not been scored on them.

### Dec 31 2026, 1:40 AM Central: after three separate reviews, still before the unseen windows were opened
Three fresh reviewers tried to break the test. The question, the draw, the model files, the inputs and the limits of the gates did not change.
What changed or has to be known:
- **Opening.** The script now refuses to run when the old bot was replayed on fewer than 95% of the drawn windows, and marks the opening before the
  first result is read. The replay, the answers and the code that writes the verdict are hashed too (`sealed_at` in the manifest).
- **Coverage** is counted as the table above says it: of the windows the old bot covers. The code had divided by the whole draw.
- **Second comparison** (the bot's own saved forecasts) was missing from the script. It is in it now.
- **Verdict.** The sentence always names the reading that is kindest to the old bot, with its range.
- **Money.** The running bot buys nothing when its own signals say nothing. The rule above also buys on its plain 50%, which makes the old bot look
  worse. Both ways are shown, and the money gate has to hold against both.
- **Old bot, closer to the real one.** Quiet windows with fewer than 700 trades were dropped by mistake and are kept now. Sums over 20 equal prices are
  added in the order the bot adds them. On 1,348 older windows with real trades the replay and the bot's own code then differ by more than 0.0001 in
  1.7% of them and name another side in 2.
- **Old bot, not copied.** The running bot cut the Chainlink weight in wild hours, and its settings allow weights by time of day that never loaded on
  the owner's computer. On older windows both make it slightly worse, so leaving them out is kind to it. Outside inputs are held still for the 26 cycles
  before the decision.
- **One leak, too small to matter.** The futures premium is missing for Jun 29 2026 and was filled with the middle value of the whole file. That is
  95 older windows; the forecast moves by at most 0.0003 and no side changes. No unseen window is touched. It stays, because the model is locked.
- **A hole in the unseen months.** The futures book is missing from Oct 7 to Oct 9 2026. In 189 windows those two inputs say "balanced".
- **Luck check.** Each shift repeated the 17 models of the ladder, not the 60 random settings.
- **Fee.** Without rounding up to a hundredth of a cent, as in the formula above. That is at most 0.01 cent a contract too kind.
- **A file with unseen results exists.** The counter for new windows was tried on Dec 28 and 29. It wrote forecasts and results of those windows to a scratch
  file. Only the inputs and forecasts were compared. No score was computed or read. The counter now refuses days that are not open yet.
