# Strategy two: what the research says, as one rule

Asked by the owner on Dec 31 2026, 11:25 AM Central: put the research into the updated strategy. Written before the live version of the forecast was tested.
Paper only. The old strategy stays as it is until the owner says otherwise.

## The rule
1. **Bitcoin only, one look with 10 minutes left and, if nothing was bought, one more with 7 minutes left.**
2. **Buy only when the forecast says a side is worth at least 2 cents more than it costs, fee included.** No opinion, no trade.
3. **Only the side Kalshi's price favors, at 80 cents or less, on paper only.** The first version said never above 50 cents; the owner's yes for paper came on Dec 31, 3:47 PM Central. Real money keeps 50 cents.
4. **Pay the seller's price at once.** The first version offered the buyer's price for 5 seconds. On real trades around the winter buys that made 1.5 cents less (-3.5 to +0.4): the offers that get filled are mostly the bad ones (R12).
5. **One buy a window.** No adding after a fall, no turning round.
6. **Hold to the end.** No take-profit, no stop, no sale with 90 seconds left.
7. **The same number of contracts every time** (25 on paper, 40 in the first version, at most $20 and the fee). No bigger bet because the bot feels sure. This said "the same dollars" until a reviewer
   showed on Dec 31 that the tests count contracts: with equal dollars the very cheap buys weigh far more, and the older result shrinks from +4 to +1.1 cents for each dollar bet (-9.7 to +12.3).
8. No trade on prices older than 20 seconds. The daily loss limit and the pause after a losing streak stay.

## Where each part comes from
| Part | What was found | Label |
|---|---|---|
| Forecast that starts from Kalshi's price | right 70.1 times in 100 against 66.7 for the old bot, 3,963 unseen windows | holds, but it is no better than Kalshi's price |
| 2 cents of room, 10 minutes left, any price | +3.7 cents a contract on older windows, +2.4 (+0.2 to +4.6) on 1,428 buys of unseen ones | a lead. Found among 30 numbers, after the opening. 91% of those buys cost more than 50 cents, which the rule forbids |
| The same, 7 minutes left | +2.8 on older windows, +1.6 (-0.7 to +3.8) on 1,103 | not shown either way |
| 5 or 3 minutes left | -1.8 and -4.6 on unseen windows. On older ones 5 minutes had looked good: +2.3 (+0.4 to +4.2) | left out. It shows how a clear plus on older months can fail |
| At 50 cents or less, 10 minutes left | 621 buys on older windows, +2.4 (-1.4 to +6.3); 132 on unseen ones, +6.6 (-1.4 to +15.0) | not shown either way |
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
Counted from public data on windows that open after the forecast is fixed (`strategy_two_lock.json`), with `python -m research.lab.count_two`. In cents a contract, beside the old strategy and beside never trading.
The bot's own paper trades are practice for the orders, not the count: its daily stops skip buys.
- **First look at 300 buys.** Whole range below zero ends it. That only catches a disaster: the range is about 5 cents wide to each side then.
- **Judged at 1,000 buys** (about four months at 7 a day). The range is about 2.7 cents wide to each side, so it can only show an edge of roughly 4 cents or more.
- **Zero inside the range at 1,000, the likeliest outcome:** it is called "not shown", nothing real is traded on it, and the owner chooses between stopping and going on to 4,000.
- **Better than the old strategy** means money per window higher with the whole 95% range above zero, **and** better than never trading. Staying out alone already beats a strategy that loses.
- "It makes money" may only be said when its own range is above zero.
- Beside the money, the forecast's error against Kalshi's price on all windows is shown. It says more with fewer windows.
- The same rule with prices up to 80 cents is counted silently next to it. The bot does not trade it.

## Added on Dec 31, 11:40 AM Central, before looking
**V1 was taken** (V2's error was not lower with the whole range).

The forecast was taught on Binance's prices, and the bot sees Coinbase's. On the first four days of Coinbase prices, fed through the bot's own code, the two gave nearly the same chance (usually 0.9 points apart),
but the bot would have bought about a third more often with one buy a window (95 buys against 71, only 51 of them the same). So the same forecast is now taught on Coinbase's own seconds, all of March 18 to August 31, and compared on May to August.
The Coinbase-taught one goes into the bot when its error on Coinbase's prices is the lower one, both looks together. Money is shown afterwards and decides nothing. The rule stays as it is.

**Result (Dec 31, 6:10 PM Central): the Coinbase-taught one goes into the bot.** All 167 days were downloaded; 51 older windows with holes in the prices are left out. May to August, each month by a forecast that had only seen earlier months, both fed with Coinbase's prices:

| Minutes left | Windows | Error against the Binance-taught one, ten-thousandths | Right, Coinbase-taught | Binance-taught | Kalshi's price |
|---|---|---|---|---|---|
| 10 | 11,575 | -2.07 (-3.69 to -0.50) | 71.37% | 71.41% | 71.43% |
| 7 | 11,574 | -1.52 (-2.73 to -0.28) | 78.72% | 78.81% | 78.89% |

It is less wrong about the chance, and no better at picking the side. Money, which decided nothing: the rule (favorite, at most 80 cents) bought 841 times, +5.5 cents (+2.7 to +8.2), against 370 times, +5.5 (+1.5 to +9.7), with the Binance-taught one.
These are the months the rule was chosen on, so this is no new proof. The winter result (+4.0 on 381) was made with the Binance-taught one on Binance's prices; this one had not been tested there, and those windows are used up. Only the count decides.
Beside the old strategy on the 1,471 windows where it could be replayed: 109 buys at +5.2 (-3.6 to +13.2) against its 122 at -6.1, better by 0.90 cents a window (-0.10 to +1.96), **not shown**.
At 50 cents or less it shows nothing: 438 buys at -1.1 (-4.9 to +2.5) with 10 minutes left, 572 at -0.5 (-3.6 to +2.5) with 7.

## Results on May to August, Binance's prices
These are the months on which the recipe and the rule were chosen, so this is not a fresh test.
- 11,624 windows, 910 buys, 7.4 a day (3 to 6 were expected). Won 33.4%, needed 32.1%: **+1.3 cents a contract (-1.5 to +4.1), not shown either way.** By month: +1.1, +3.7, -8.2, +5.5.
- 519 of the buys come from the look with 7 minutes left. Paid a minute later it is +0.6 (-2.3 to +3.4). Without its three best days +0.2.
- With other price limits: 60 cents +2.7 (+0.3 to +5.3), 70 cents +3.4 (+0.9 to +5.7), 80 cents +3.4 (+1.2 to +5.6) on 1,850 buys, no limit +3.5 (+1.6 to +5.3). The lead sits above 50 cents. Picked after looking, so again only a lead.
- **The old strategy** on the 1,479 windows where it could be replayed, 10 minutes left, its side at 40 to 50 cents when its own signals said something: 122 buys, -6.1 cents (-14.7 to +2.3). Strategy two there: 120 buys, +0.3 (-7.4 to +8.0).
  Better by 0.53 cents a window (-0.40 to +1.47), **not shown**. Never trading would be better by 0.51 (-0.18 to +1.24): nearly all of the gain is the old one's loss. Its smallest edge, quiet hours, path filter, other moments, stops and other bets are not in the replay; with its filters it buys less.

## What three reviewers found (Dec 31, noon Central), and what changed
- The bot stopped for the day after about one lost buy (a $20 fall from the day's best). Off now; the $100 daily limit stays.
- The old strategy had been charged with 106 buys it would not have made. Counted right now; the numbers above are the new ones.
- Equal dollars and equal contracts were mixed. The plan did not say what happens when nothing is shown. Both are written down above.
- Trades of the running second were left out, so a jump made the bot see an old price beside a new quote. They count now.
- A slow computer clock, a missing last result, missing quotes after a pause and a hole in the prices before the open gave a wrong chance without a word. Now the clock is corrected by the exchange's own time, and in the other cases there is no forecast and the log says why.
- Coinbase's swings look about 10% bigger than Binance's, which pulls the forecast towards the cheap side. That is why it is taught again on Coinbase.
- When only part of the 40 contracts was on sale, the rest was never bought. It is bought now, as long as the rule still holds.
- After a restart the bot forgot an open buy and could have bought the same window twice. Open buys are read back from the database at the start.
- Its loss pause of ten minutes and the old strategy's switches on the dashboard also touched it. It has its own switch now and no pause; the $100 daily limit stays.
- The commands that stop the old bot would have stopped this one too. They now leave it alone.
- Checked and right: in 345 replayed windows never two buys or two sides, highest price 49 cents, all settled, the old strategy unchanged, and no way for it to send a real order.

## Added on Dec 31, 3:29 PM Central: follow the market
The owner, 12:11 PM: "We should always be following the market. It's like the only reason we bet against it is to scalp it."
Tested as R10 (`round_two_protocol.md`). Buying only Kalshi's favorite held up on last winter's windows, which the rule never saw; the scalps against it did not. So the rule becomes:

- **Only the side Kalshi's price already favors** (`strategy.value_hold_favorite_only`), at the same two looks, with the same 2 cents of room, held to the end. No bets against the market.
- **At most 80 cents, on paper only.** A favorite costs more than 50, so this needed the owner's yes, which came at 3:47 PM Central. It buys 25 contracts, so a buy stays at $20 or less. Every other settings file keeps 50 cents, and this strategy refuses live mode.
- **2 cents below break-even.** The owner: "As much as you can until you break even." Break-even is what the forecast says a side is worth, less the fee, so the bot already has such a limit in every window. The buys between break-even and 2 cents below it
  lost 2.4 cents a contract on May to August (R11) and made 2.1 last winter, not shown. So the 2 cents stay, and buying right up to break-even is counted beside it.
- Expect 4 to 8 buys a day.

**The count** (`python -m research.lab.count_two`) follows four rules on the same new windows: the favorite at 80 cents or less (the main one), the same right up to break-even, any side at 50 cents or less, any side at 80 cents or less. What ends it stays as written above, for the main one:
first look at 300 buys, judged at 1,000. The range is about 5 and 2.7 cents wide to each side then, so 1,000 buys can show an edge of about 3 to 4 cents, and only if it is really there.

**The count started on Dec 31 2026, 6:10 PM Central** (`strategy_two_lock.json`). The first window in it opened at 6:15 PM. From here the forecast file and `src/strategy/value_hold.py` are fixed: the count refuses to run when one of them changes.

## Added on Dec 31, 7:25 PM Central: last winter Kalshi's price ran late
Another thread of this project found it in eight other coins and pointed at Bitcoin. Checked here (`python -m research.lab.r10_market late`): how much of the forecast's difference from Kalshi's middle price is gone one minute later,
and the same buys at the seller's price at once and one minute later. This explains a result that was known; it judges nothing.

| Windows, forecast | Gone in a minute, 10 and 7 minutes left | Buys | At once | A minute later |
|---|---|---|---|---|
| Dec 10 to Mar 18, taught on Binance (R10) | 36% and 46% | 381 | +4.0 (+0.2 to +7.6) | **+1.4 (-2.3 to +4.7)** |
| May to August, taught on Binance | 17% and 13% | 990 | +5.8 (+3.0 to +8.5) | +5.1 (+2.3 to +7.6) |
| May to August, taught on Coinbase, as in the bot | 15% and 14% | 841 | +5.5 (+2.7 to +8.2) | +4.6 (+2.0 to +7.1) |
| Dec 10 to Mar 18, taught on Coinbase, fed with Binance's prices | 21% and 34% | 833 | +5.4 (+3.1 to +7.7) | +3.2 (+0.9 to +5.4) |

- **The only result on windows the rule had never seen leans on a slow market.** Most of its +4.0 is gone for anyone who buys a minute later. On May to August that is not so, but the rule was chosen there.
- The last line is a second look at used-up windows with another forecast. It was seen by accident, when this check first ran with the bot's new file. It is no new proof, and it is written down because it was seen.
- So the honest size for new windows is smaller than the +1 to +4 cents said before: zero is well possible.
- Nothing in the rule or the forecast changes. The count now also shows the same buys one minute later, beside the verdict and without a say in it. This was added before the count had been read for the first time. The winter result is never added to the live one.

## Added on Jan 1 2027, 2:50 PM Central: choppy windows
The owner asked whether the strategy should use how often the lead flips, where that started and where it ends. Tested as R13 in `round_two_protocol.md`, rule written first: as an input it does not make the forecast better; as a filter the buys in choppy windows
made 3.6 cents more than the calm ones, but the range holds zero (-2.2 to +9.5); a third look with 5 or 3 minutes left in choppy windows is not shown to pay. **The rule stays as it is.** The count shows its buys by number of flips beside the verdict, without a say in it.
