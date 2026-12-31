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
