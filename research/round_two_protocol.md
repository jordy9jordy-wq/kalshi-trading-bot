# Round two: rules, written before any test (Dec 31 2026, 10:45 AM Central)

Round one gave 5.2% more right calls than the old bot and nothing on top of Kalshi's price. The owner asked for the 10%.

## What 10% means
With 10 minutes left the old bot is right 66.7 times in 100. 10% more is 73.3. Kalshi's price is right 70.0.
Kalshi's side is little more than "where is Bitcoin now, above or below the line". Five minutes of movement are known then, ten are not. For a price that wanders with
no direction that alone gives about 70 in 100. To be right 73.3 times, a forecast has to foretell about 17% of the movement of the next ten minutes (its variance).
The strongest effect we have measured so far foretells well under 1%. So round two looks for **new information**, not for more indicators on the same prices.

## Ideas (seven, no more)
| Id | New information | Why it could help | Ends when |
|---|---|---|---|
| R1 | Kalshi's own trades, second by second, with size and who was in a hurry | a big buyer may know something the quote does not show yet | rule below |
| R2 | Kalshi's prices for other coins and for the hourly Bitcoin market at the same second | the crowd's view of the direction may show there first | rule below |
| R3 | Every single trade on the Binance futures market (price lead, big orders) | futures often move before the spot price | rule below |
| R4 | A direction model trained on five years of Bitcoin minutes instead of nine months of windows | 100 times more examples for a small effect | rule below |
| R5 | More windows (from Dec 10 2025) and all moments of a window together | the same inputs, learned from more cases | rule below |
| R6 | Kalshi's order book from the owner's recorder, Dec 17 to 31 | waiting orders may lean one way | look only: too few windows for a verdict. A good sign means it is recorded and tested on new windows |
| R7 | Polymarket's price for the same 15 minutes | two crowds may be right more often than one | rule below. Needs the owner's permission for the two addresses |

## Rules
- Data for choosing: windows that close up to Aug 31 2026. Each month May to August is forecast by a model that learned only from what came before (one day gap), 10 minutes left, as in round one.
- **The windows of September to December are used up.** Nobody scores a round-two idea on them, not even to look. (R6 is the exception by its nature and is a look, not a test.)
- Every idea is measured as an addition to what we have: the same two models with and without it. At most three versions per idea, all reported.
- Only what was known at the decision second. Trades and quotes at or before it. Results of earlier windows only through the line of the next window, which is public when that opens.
- **An idea goes on** only if the error (Brier) falls below that of blend-1 and of Kalshi's price with the whole 95% range (days drawn 10,000 times), and right calls do not fall.
  Seven ideas are tried, so the range that counts for "found" is 99.3%; between 95% and 99.3% it is called a lead.
- What goes on is checked by a separate reviewer who tries to break it, then put into one new forecast, "blend-2", trained on all windows up to the day before the lock.
- blend-2 is locked before its first window opens and counted **once**, on the first 2,400 new windows after the lock, against the old bot, blend-1 and Kalshi's price.

## Expected, written before looking
Each idea adds less than 0.3 points of right calls. R3 and R7 are the likeliest to help. None brings 73.3. If all seven end, the honest answer is that 10% is not reachable with 10 minutes left by any forecast we know how to build, and that is what the owner is told.

Nothing here places an order or changes `src/` or `config/`.

## Results of R1 to R7 (Dec 31, 11:57 AM Central): all seven end
Change against blend-1 on 11,624 older windows. Error in ten-thousandths, below zero is better; every range crosses zero. Points are extra right calls in 100.

| Id | Best version: error | Points | Verdict |
|---|---|---|---|
| R1 Kalshi's own trades (12.1 million of them) | -0.26 (-0.99 to +0.48) | +0.12 (-0.03 to +0.27) | ends |
| R2 other coins and the hourly market on Kalshi | -0.15 | | ends |
| R3 every Binance futures trade | -0.05 | | ends |
| R4 five years of Bitcoin minutes | +0.13 | | ends |
| R5 8,617 more windows, all six moments | -0.47 (-2.88 to +2.06) | +0.22 (-0.03 to +0.48) | ends |
| R6 Kalshi's order book, two weeks | a look only | | too few windows |
| R7 Polymarket's price | -0.67 (-1.45 to +0.13) | | ends |

So there is no blend-2. As written above: 10% is not reachable with 10 minutes left by any forecast we know how to build.

## R8 and R9, added Dec 31, 11:58 AM Central, before any of it was run
The owner: "a lot of our strategies ... could have helped in adjusting things. Or calibrating things." Fair point: they were tested as trades of their own, most never as a correction of a forecast.
So each old strategy is now an input: at the decision second it says up, down or nothing, and the model may learn how far that should move the chance.

| Id | What | Versions |
|---|---|---|
| R8a | the chart strategies of the owner's lab (sweeps, gaps, order blocks, breaks of structure, VWAP, value area, momentum, trend, breakout and retest and the rest), settings as they were used | every strategy as its own input |
| R8b | the 40 candle setups on the 1, 3, 5 and 15 minute charts | up votes minus down votes for each chart, and the votes together |
| R8c | the setups from the owner's 16 books | votes by family |
| R9 | the same votes as a filter for strategy two: skip a buy when they point the other way | two: skip when against, buy only when they agree |

Same rule as R1 to R7 for R8: error below blend-1 and below Kalshi's price with the whole range (99.3%) below zero, right calls not lower. Ten ideas now, so 99.5% counts for "found"; between 95% and 99.5% is a lead.
R9: cents a contract of the kept buys against the skipped ones, whole 95% range above zero, on the May to August buys of strategy two (910 at 50 cents or less, and 2,214 at any price). One look each.
**Expected:** R8 changes right calls by less than 0.2 in 100. Candle setups move the odds by 2 to 5 points on their own, but Kalshi's price already holds most of it. R9: no difference that can be shown.
No setting is changed after seeing a result. If something passes, it goes into the forecast before that is fixed for the count; the used-up months are not touched.
