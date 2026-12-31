# Strategy two: what the research says, as one rule

Asked by the owner on Dec 31 2026, 11:25 AM Central: put the research into the updated strategy. Written before the live version of the forecast was tested.
Paper only. The old strategy stays as it is until the owner says otherwise.

## The rule
1. **Bitcoin only, one look with 10 minutes left and, if nothing was bought, one more with 7 minutes left.**
2. **Buy only when the forecast says a side is worth at least 2 cents more than it costs, fee included.** No opinion, no trade.
3. **Never above 50 cents** (the owner's rule for the bot).
4. **Offer the buyer's price for 5 seconds, then pay the seller's price** if the rule still holds at that price.
5. **One buy a window.** No adding after a fall, no turning round.
6. **Hold to the end.** No take-profit, no stop, no sale with 90 seconds left.
7. **The same dollars every time.** No bigger bet because the bot feels sure.
8. No trade on prices older than 20 seconds. The daily loss limit and the pause after a losing streak stay.

## Where each part comes from
| Part | What was found | Label |
|---|---|---|
| Forecast that starts from Kalshi's price | right 70.1 times in 100 against 66.7 for the old bot, 3,963 unseen windows | holds, but it is no better than Kalshi's price |
| 2 cents of room, 10 minutes left | +3.7 cents a contract on older windows, +2.4 (+0.2 to +4.6) on 1,428 buys of unseen ones | a lead. Found among 30 numbers, after the opening |
| The same, 7 minutes left | +2.8 on older windows, +1.6 (-0.7 to +3.8) on 1,103 | not shown either way |
| 5 or 3 minutes left | -1.8 and -4.6 on unseen windows | left out |
| At 50 cents or less | 132 buys, +6.6 (-1.4 to +15.0) | not shown either way |
| Buyer's price for 5 seconds first | 0.6 to 0.9 cents a contract cheaper | holds. A saving, not an edge |
| Hold to the end | no early sale of about 4,000 kinds beat it; sales at 65 or 75 cents, half at 75, and out at half the price lost | holds |
| One buy a window | adding to the loser or to the winner lost | holds |
| Same dollars | the bigger bet was never shown to pay | caution |

## What is left out, because it lost or never showed anything
The old bot's chart indicators, its trend bet after a streak, buying against a panic, sure things late, market making, take-profit, stop-loss, the sale with 90 seconds left,
bigger bets by Kelly, trading with or against the four-hour trend, following big orders, other coins as a lead.

## The live forecast
The tested forecast ("blend-1") needs Binance files that come a day late, and Binance does not serve US addresses. So the bot needs one made only from what it has at that second:
Kalshi's quotes and lines, and Coinbase's price. No volumes, no futures, no other coins. Two versions, both learned like blend-1, month by month from the past only, May to August:
- **V1**: a straight model on the live inputs, averaged with "Kalshi's price and the fair value".
- **V2**: V1 and boosted trees.

V1 is taken, because it is a short list of numbers anyone can read, unless V2's error is lower with the whole 95% range. The rule above is not changed after seeing money.

## Expected, before looking
- The live forecast is as right as Kalshi's price, within 0.3 points, and a little less sharp than blend-1.
- The rule buys in 3 to 6 windows a day at most, on many days in none.
- Money at 50 cents or less: somewhere between -2 and +4 cents a contract, range includes zero. **Against the old strategy it does better mainly because it stays out.**

## What ends it
Counted on new windows only, on paper, beside the old strategy on the same windows. First look at 300 buys: whole range below zero ends it. Judged at 1,000 buys.
Better than the old strategy means: money per window higher, whole 95% range of the difference above zero. "It makes money" may only be said when its own range is above zero.

## Added on Dec 31, 11:40 AM Central, before looking
**V1 was taken** (V2's error was not lower with the whole range).

The forecast was taught on Binance's prices, and the bot sees Coinbase's. On the first four days of Coinbase prices, fed through the bot's own code, the two gave nearly the same chance (usually 0.9 points apart),
but the bot would have bought about half as often again (116 buys against 78). So the same forecast is now taught on Coinbase's own seconds, all of March 18 to August 31, and compared on May to August.
The Coinbase-taught one goes into the bot when its error on Coinbase's prices is the lower one, both looks together. Money is shown afterwards and decides nothing. The rule stays as it is.
