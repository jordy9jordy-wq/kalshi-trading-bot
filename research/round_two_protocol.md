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

## R10, added Dec 31, 12:14 PM Central, before any of it was run (commit 9f16c90)
The owner, 12:11 PM: "We should always be following the market. It's like the only reason we bet against it is to scalp it."
Strategy two at 50 cents or less buys mostly the side the market does not favor. So its buys are split in two, and each half is judged on its own.

**Forecast:** the file the bot loads (learned on Mar 18 to Aug 31 2026), not learned again. **Looks:** 10 minutes left, then 7. One buy a window. A side must be worth 2 cents more than ask plus fee.
- **A, with the market:** the side Kalshi's price favors (middle of bid and ask above 50 cents), ask at most 80 cents. Held to the end.
- **B, against the market:** the other side, ask at most 50 cents. Three ways out: B0 held to the end; B1 a scalp: at once an offer to sell 10 cents higher, and if nobody takes it, sold at the
  buyer's price with 2 minutes left, whatever that is; B2 the same offer, but held to the end if nobody takes it. The offer counts as taken only when a later minute's best buyer was at least 1 cent above it. No fee on the offer, the usual fee on the late sale.

**Judge:** Bitcoin windows closing Dec 10 2025 to Mar 18 2026 (about 8,600). The forecast never learned from them and this rule was never scored on them. They lie before the months it learned from, so this shows whether the lead holds elsewhere, not whether it holds next month.
R5 used them to learn, but its scores were on May to August only. May to August is shown beside it, but the price limit was looked at there before (80 cents or less +3.4, 50 or less +1.3), so it decides nothing.
- A at or below zero, or its range wholly below +1 cent: dropped. Whole range above zero: "held on windows it never saw", still paper only and still to be counted on new windows. Else: not shown.
- B1 or B2 enters the rule only if its own range is above zero, or if it beats B0 with the whole range and is itself above zero. Else there are no bets against the market in the new version at all, because the owner wants them only as a scalp.
- Shown beside it, not rules: paid one minute later, gap of at most 2 cents, months.

**Expected:** A 0 to +3 cents. B0 -2 to +2. The scalps 1 to 2 cents worse than holding: about 4,000 kinds of early sale were tried before and none beat holding.
A costs more than 50 cents by its nature. The bot's limit of 50 cents is the owner's rule and stays until they change it.
The other half of the idea (waiting for a dip on the 1 and 3 minute charts, then buying the favorite) belongs to the owner's paper calls and is tested there, not here.

## Result of R10 (Dec 31, 12:15 PM Central; checks finished 3:26 PM)
| Buys on Dec 10 to Mar 18, never seen by the forecast or the rule | Buys | Won | Needed | Cents a contract | Verdict by the rule above |
|---|---|---|---|---|---|
| A, with the market, 80 cents or less, held | 381 | 73.2% | 69.2% | **+4.0 (+0.2 to +7.6)** | **held on windows it never saw** |
| B0, against it, held | 130 | 43.1% | 36.0% | +7.1 (-0.2 to +14.9) | not shown |
| B1, against it, scalp, out with 2 minutes left | 130 | | | -2.0 (-5.1 to +1.3) | not shown; May to August -4.9 (-6.0 to -3.9), lost |
| B2, the same offer, else held | 130 | | | -2.2 | not shown |

So the new version makes no bets against the market. May to August, where the price limit had been looked at: A +5.8 (+3.0 to +8.5) on 990, B0 +1.3 (-1.5 to +4.1) on 910.

**A blind rebuild** from the description alone: 383 buys, +4.1; no look-ahead found; the forecast file gives the same chances as the bot's own code.
**A second checker tried to break it:**
- *Prices really paid* (Kalshi's public trades around all 381 buys): the first real buyer after 1, 2, 5, 15 and 30 seconds paid a price that leaves +3.9, +3.8, +3.4, +3.5 and +2.9. In 31 of 100 nobody bought at that price
  or lower within ten seconds, and only in 32 of 100 did 40 contracts trade there. The winter market was thin. On 69 buys of May to August with trades on file 83 of 100 had room for 40.
- *Is it just the favorite?* No. Every favorite at 80 cents or less, 10 minutes left, lost 2.4 cents a contract (6,125 windows). Against favorites at the same price and moment the buys are +6.9 better (+3.0 to +10.5).
- *Other settings:* every margin from 0 to 5 cents and every limit from 65 cents up is above zero (0 cents: +2.7 on 1,347; 3 cents: +8.7 on 227). Up to 60 cents it is zero or below.
- *What speaks against it:* paid a minute later +1.4 (-2.3 to +4.7). Without the 3 best days +2.4 (-1.5 to +5.9), without the 10 best -1.4. February -1.4. With days cut at midnight Central the range starts at -0.6. Allowing for three rules looked at, -0.6 to +8.6.
- *On the price the bot sees:* fed with Coinbase instead of Binance on 28 days, 93 buys instead of 227 (+3.3, -5.6 to +10.9), only 69 of them the same. Too few to say more; it is why the forecast is being taught again on Coinbase.

- *Kalshi's price ran late that winter* (checked Dec 31, 7:25 PM): 36 to 46% of the forecast's difference from it was gone a minute later, against 13 to 17% on May to August. Numbers in `strategy_two.md`.

Honest size for new windows, written before that last point: +1 to +4 cents; with it, zero is well possible. **A lead to be counted, not proof.** The windows of Dec 10 to Mar 18 are used up for this rule now.

## Results of R8 and R9 (Dec 31, 3:43 PM Central)
**R8, as advice for the forecast: all three end.** Change against blend-1 on 11,624 windows, error in ten-thousandths, below zero is better.

| Id | Error | Points |
|---|---|---|
| R8a, 23 votes of the lab's chart strategies | +0.07 (-0.94 to +1.11) | -0.09 |
| R8b, votes of the 40 candle setups on four charts | +0.15 (-0.43 to +0.75) | -0.01 |
| R8c, votes of the 16 books' setups | -0.07 (-1.10 to +0.95) | -0.09 |

Two of the 187 book setups (Angell's two trends, lag-one correlation) looked at a candle after the decision second. The check caught them and they do not vote.

**R9, as a filter for the buys.** Kept buys against skipped ones, cents a contract, 12 looks:
- 910 buys at 50 cents or less: none of the six shows anything (-4.2 to +2.9, every range across zero).
- 2,214 buys at any price: the chart strategies and the books show nothing. **The candle setups do:** skip a buy when they point the other way, +5.6 on 1,358 kept, +0.1 on 856 skipped, difference +5.5 (+1.9 to +9.3);
  buy only when they agree, +4.6 (+1.4 to +7.8). This passes the line written above, just, after 12 looks.
- Seen beside it, not a judge: on the 990 buys of Kalshi's favorite at 80 cents or less the same skip gives +7.9 on 748 kept and -0.5 on 242 skipped, +8.5 (+1.7 to +15.5).

A warning: candles and Kalshi's favorite mostly point the same way, so part of the difference may be "with the market" once more. The second line of numbers says it is not all of it.

## R9b, added Dec 31, 3:43 PM Central, before it was run (commit 5ec47a6, 3:43:57)
The candle filter goes to the winter windows (Dec 10 to Mar 18), where neither it nor its votes were ever scored. **Rule:** of the 381 buys of R10's rule A, skip those where the sum of the candle votes (40 setups, 1, 3, 5 and 15 minute charts,
the same sum as in R8b, 10 minutes before the close) points the other way. Nothing is tuned.
- Kept against skipped, whole 95% range above zero: it goes into the rule.
- Difference above zero, range across zero: not in the rule, counted silently beside it on new windows.
- Difference at or below zero: dropped.

**Expected:** +2 to +5 cents, range across zero, because only about 90 buys will be skipped. A range of about 10 cents to each side cannot show much.

**Result of R9b (Dec 31, 3:44 PM Central): dropped.** 304 winter buys kept at +3.8, 77 skipped at +4.7: difference -0.8 cents (-13.8 to +11.8). Buying only when the candles agree: -0.7. So the line R9 passed was most likely luck of 12 looks.
None of the old strategies goes into the updated one, neither as advice nor as a filter. That closes these exact versions, no others.

## R11: right up to break-even (rule written Dec 31, 3:49 PM Central, before the run)
The owner, asked for the highest price: "As much as you can until you break even." On the card they chose 80 cents, paper only.
The bot already stops at a price per window: what the forecast says the side is worth, less the fee, less 2 cents. Break-even is the same without the 2 cents.
- **Question:** what do the extra buys bring that lie between break-even and 2 cents below it? Kalshi's favorite at 80 cents or less, 10 then 7 minutes left, held.
- **Data:** May to August 2026 only, the months where the rule was chosen. The winter windows are used up. So this can only choose, never prove.
- **Expected:** the extra buys bring about nothing, between -1 and +2 cents, because the forecast is only a little better than the price.
- **What ends it:** if the extra buys make less than +1 cent, or their 95% range includes zero, the 2 cents stay, and "up to break-even" only runs along in the count as a side line.

**Result of R11 (Dec 31, 3:50 PM Central): the 2 cents stay.** Numbers in `results_data/r11_break_even.json`, cents a contract after fees.

| How far below break-even | May to August | Dec 10 to Mar 18 (used up, not a judge) |
|---|---|---|
| 2 cents, the rule | +5.8 (+3.0 to +8.5) on 990 | +4.0 (+0.2 to +7.6) on 381 |
| right up to break-even | +0.4 (-1.5 to +2.2) on 2,763 | +2.7 (+0.5 to +4.9) on 1,347 |
| only the extra buys | **-2.4 (-4.3 to -0.4) on 1,773** | +2.1 (-0.4 to +4.8) on 966 |

The two blocks disagree about the extra buys, so buying right up to break-even is counted beside the main rule on new windows and decides nothing there. One cent of room was above zero in both blocks (+3.6 and +4.7), seen after looking: not used.

## R12: offer first, or pay at once (rule written Dec 31, 3:57 PM Central, before the run)
The bot offers the buyer's price for 5 seconds and then pays the seller's price. That saved 0.6 to 0.9 cents on ordinary buys. But these buys are picked because the price is behind, and it moves our way within seconds, so the good ones may run off and only the bad ones get filled.
Another rule of the owner's (V6, other coins, first minute of a window) lost money by waiting at the buyer's price.
- **Question:** on the 381 winter buys of R10, with Kalshi's public trades around each one, what does each way make? *Pay at once:* the price of the first real buyer from the decision second on. *Offer first:* filled at our price when a trade goes through **below** it within 5 seconds
  (we are last in the queue), else the price of the first real buyer after 5 seconds, and no buy when that is above 80 cents or no longer 2 cents under break-even. A looser version counts a trade **at** our price as a fill.
- **Judge:** cents a window over all 381, both ways on the same windows. No buy counts as zero.
- **Expected:** offering first is between -0.5 and +0.5 cents, range across zero.
- **What decides:** the bot offers first only if the cautious version is better with its whole 95% range above zero. Otherwise it pays at once, which is what the count on new windows assumes. May to August is shown beside it where trades are on file.

**Result of R12 (Dec 31, 3:58 PM Central): the bot pays at once.** `results_data/r12_offer.json`, `python -m research.lab.r12_offer`. Cents a window over the 381 winter buys, at prices from Kalshi's public trades:

| Way | Cents (95% range) |
|---|---|
| Pay at once | +3.6 (-0.0 to +6.8) |
| Offer first, last in the queue | +2.1 (-1.6 to +5.4) |
| Offer first, any trade at our price counts | +3.3 (-0.4 to +6.7) |
| Offer first (last in the queue) minus at once | -1.5 (-3.5 to +0.4) |

Why: the offers that got filled were the bad buys (-2.2 when paid at once), the ones that ran off were the good ones (+5.2). So "a waiting order is cheaper" holds for ordinary buys, not for these.
Not shown that offering is worse either, but the rule asked for it to be better. On 69 buys of May to August with trades on file the difference is +0.3 (-4.2 to +4.6): says nothing.
The honest size at real prices is the first line, and its range now just touches zero.

## The dip rule V6 (from the owner's other thread, judged there on Dec 31)
Kalshi's favorite, 2 cents cheap by another formula, after a dip that turned, in the first minute of a window. On eight other coins, 2,392 entries: +1.8 cents (-0.0 to +3.6) at the seller's price, +1.4 (-0.4 to +3.2) a second later: **not shown either way.**
The dip added nothing there: the cheap favorite without a dip made +1.6 (+0.6 to +2.6) on 7,883. So V6 is not built into the bot. The cheapness is what counts, here and there.

## R13: choppy windows (rule written Jan 1 2027, 2:43 PM Central, before any of it was run)
The owner: when the lead "keeps flipping", look at "which it starts the flip floppy and which one it ends", and use that in the strategy. Once the flip gauge turns cold the side ahead should hold.
Another of the owner's threads owns the gauge and counts where choppy windows start and end, and tests trades on that alone. Here only one question: **does it make strategy two better?**
Strategy two's rule, its forecast and its count on new windows stay exactly as they are.

**The reading** (the gauge's own meaning of a flip, from Kalshi's minute prices up to the decision second and nothing later): who is ahead at the end of each finished minute, by the middle price; an exact 50 is skipped.
*Flips* = how often that changed so far. *Choppy* = two or more. *Started on* = the side ahead before the first flip. *Ahead for* = finished minutes in a row with the same side ahead.
Counted beforehand, without looking at any result: 19 in 100 windows are choppy with 10 minutes left, 31 with 7, 37 with 5, 40 with 3.

**Data:** May to August 2026, the forecast as in the bot (taught on Coinbase), each month from the past only. These months can choose, they cannot prove. September to December and last winter stay closed.

| Id | Question | Tries | It goes on only if |
|---|---|---|---|
| R13a | Does the forecast get better when it knows the reading? | 2: the four numbers as plain inputs; the same plus "choppy" times the price | the error falls with its whole 95% range, 10 and 7 minutes left together |
| R13b | Of the 841 buys, are the ones in choppy windows better or worse? | 1 split (choppy or not). Shown beside it, not a judge: bought side = started on or not, gauge cold or not | the difference has its whole 95% range on one side of zero |
| R13c | A choppy window settles later. Does a third look pay, only in choppy windows without a buy so far? Same rule: Kalshi's favorite, at most 80 cents, 2 cents cheap by the forecast, held | 2 looks: 5 and 3 minutes left | at least 100 buys, above zero with its whole 95% range, **and** better than the same look in calm windows |

**Expected.** R13a: nothing, under 0.3 ten-thousandths, because the price already holds it. R13b: the difference crosses zero; choppy buys are about 150 to 250, so only 10 cents or more could show. R13c: few buys, between -2 and +3 cents, range across zero, and no better than calm windows.
**What ends it.** Anything that misses its line ends in this exact form. Anything that passes is a lead found after five tries: it is counted silently on new windows beside the running count, in its own file, and changes nothing there.

**Result of R13 (Jan 1 2027, 2:46 PM Central): all three miss their line.** `results_data/r13_flip.json`, `python -m research.lab.r13_flip`. May to August, 11,575 windows, 123 days.

R13a, error against the bot's forecast in ten-thousandths, 10 and 7 minutes left together (below zero is better): the four numbers -0.26 (-2.45 to +1.90), with "choppy times price" +0.39 (-1.76 to +2.52). Right calls 71.4 and 78.7 become 71.5 and 78.9. **Ends.**

| R13b, cents a contract after fees | Buys | Won | Needed | Cents (95% range) |
|---|---|---|---|---|
| all | 841 | 74.1 | 68.6 | +5.5 (+2.7 to +8.2) |
| choppy, two or more changes so far | 187 | 74.3 | 66.0 | +8.3 (+3.2 to +13.4) |
| calm | 654 | 74.0 | 69.3 | +4.7 (+1.5 to +7.8) |
| choppy minus calm | | | | **+3.6 (-2.2 to +9.5): ends** |

Beside it: in choppy windows the bought side was the one it started on in 136 buys (+6.8) and the other one in 51 (+12.2), difference -5.4 (-20.6 to +10.2). The gauge was never cool at a buy: at 80 cents or less, with 7 or more minutes left, it cannot be.

| R13c, a third look, windows without a buy so far | Choppy | Calm | Choppy minus calm |
|---|---|---|---|
| 5 minutes left | +4.0 (-2.3 to +10.2) on 217 | -4.5 (-12.4 to +2.9) on 157 | +8.4 (-0.5 to +17.9) |
| 3 minutes left | +1.4 (-5.9 to +8.7) on 146 | -9.1 (-21.4 to +2.8) on 76 | +10.6 (-3.9 to +25.0) |

**Ends**, both: the range holds zero. This late the forecast is also no better than Kalshi's price (error +3.7 with 5 minutes left, +6.5 with 3). Every favorite at 80 cents or less in a choppy window: -0.5 (-2.2 to +1.2) on 2,161 and -1.6 (-4.1 to +0.9) on 1,562.

What is worth knowing: choppy came out above calm in all three comparisons, each time with zero inside. Another of the owner's threads split its own cheap buys the same way, with another formula and more windows, and got +0.9 (-1.4 to +3.1) on Bitcoin and 0.0 on eight other coins. So if there is anything, it is small.
**Changed after the result, and said so:** R13b was to end here. The owner asked for exactly this, and it costs nothing, so the count on new windows also shows the main rule's buys by how often the lead had changed (none or one, two, three or more). It decides nothing, and no result of it is shown before 1,000 buys. Added before the count was read for the first time.

Closing note (Jan 1 2027, 3:00 PM Central): the two fields R13a left out, the highest lead so far of each side, were tested by the thread that owns the gauge, beside Kalshi's price: no lower error on September and October. So they are not tried here. Its six trades on choppy windows alone: none passed.

## R14: long-run delta (rule written Jan 1 2027, 4:18 PM Central, before any of it was run)
The owner: use delta, "long term large scale data in terms of buying and selling". Delta here = Bitcoin bought by people in a hurry minus Bitcoin sold by people in a hurry (taker buys minus taker sells), added up.
**Is it new?** Tested before: 10 seconds to 15 minutes (round one), up to 1 hour on five years of minutes (R4), every futures trade up to 5 minutes (R3). Nothing longer. So 4 hours to 30 days is new, and so is delta against what the price did over the same hours.

**Data:** every minute of Binance, spot BTCUSDT and the USDT perpetual, Jan 1 2021 to Aug 31 2026: volume and the part bought by takers. September to December 2026 and last winter's Kalshi prices stay closed.
**The readings,** known when the last minute before the decision has closed. Spans: 4 hours, 12 hours, 1, 3, 7 and 30 days. Markets: spot and futures. For each: delta as a share of all volume in the span, in steps of its own usual size over the 90 days before (at most 4).
- *With:* the reading itself. Buyers in control, so up.
- *Against the price:* the reading minus what the price move of the same span explains (straight line, learned on 2021 to 2024). Buyers pushed and the price did not follow, or the other way round.

| Id | Question | Tries | It goes on only if |
|---|---|---|---|
| R14a | Does it know where the next 15 minutes go? No Kalshi price needed: is the average of the window's last minute at or above the average of the minute before it opened | 1 judge: a straight model on all 24 readings, learned on 2021 to 2024, scored on Jan 2025 to Aug 2026. Shown beside it, not a judge: each of the 24 alone, direction taken from 2021 to 2024 | right more than 50 in 100 with its whole 95% range (whole weeks drawn again). To pay at 50 cents it has to reach 51.75 |
| R14b | Does it know anything Kalshi's price does not, 10 minutes left? | 2 through `round2.evaluate`: the model's one number; the twelve *with* readings as they are | the rule of round two: error lower than blend-1 and than Kalshi with the whole 95% range |
| R14c | Does it make strategy two better? | 2 splits of the 841 buys: bought side with or against the model's number; with or against the plain 1-day delta (spot and futures together) | the difference in cents has its whole 95% range on one side of zero |
| R14d | Does following it pay by itself? | 1: 10 minutes left, buy the side of the plain 1-day delta at the seller's price, hold. Mar 19 to Aug 31 | above zero with its whole 95% range |

**Expected.** R14a: 50.0 to 50.5. Reason: a good daily signal explains about 1 part in 100 of the next day. Spread over 96 windows that is a push of about 0.003% a window, against a usual move of about 0.2%. R14b: nothing, under 0.3 ten-thousandths. R14c: range across zero, about 420 buys on each side, so only a difference of 6 cents or more could show. R14d: minus the fee and the spread, -2 to -3 cents.
**What ends it.** Anything that misses its line ends in this exact form. Anything that passes is a lead after six tries: counted silently on new windows, and it changes nothing in the running count of strategy two.

**Result of R14 (Jan 1 2027, 4:20 PM Central): it knows a little about the next 15 minutes, and Kalshi's price already holds it.** `results_data/r14_delta.json`, `python -m research.lab.r14_delta`. Nothing after the decision is used (`check`: 6 of 6, and the check notices a peek).

| Id | Result | Verdict |
|---|---|---|
| R14a | right 50.98 in 100 (50.58 to 51.39) on 58,368 windows, Jan 2025 to Aug 2026. Passes its line. Below the 51.75 it needs to pay at 50 cents. The direction is the other way round: after hours of more buying than selling, a little more often **down**. All of it sits in 4 and 12 hours; 3, 7 and 30 days are at 50 | real, too small to pay |
| R14b | error +0.08 (-0.30 to +0.47) and +0.16 (-0.85 to +1.18) ten-thousandths on 11,624 windows | ends, both |
| R14c | with the model's number +5.4 on 399 buys, against it +5.5 on 442, difference -0.1 (-6.0 to +5.7). With the 1-day delta +4.9 on 419, against +6.1 on 422, difference -1.3 (-6.5 to +3.6) | ends, both |
| R14d | -1.7 cents (-2.4 to -1.1) on 15,664 buys | lost |

## R14e and f: two follow-up questions (rule written Jan 1 2027, 4:21 PM Central, before running them)
Seen beside R14a, not a judge: in the tenth of windows where the number is strongest it was right 53.1 in 100 (51.9 to 54.4). That was at the open, and R14b and c looked 5 minutes later. So:
- **R14e, at the open.** The number known at the open; Kalshi's first price, at the end of the window's first minute. (1) Does the number lower the error of Kalshi's price? Two straight models learned month by month from the past only (May to August), Kalshi's price alone against price and number. Passes if the error is lower with the whole 95% range. (2) Buy the number's side in the strongest tenth (limit from 2021 to 2024) at the seller's price of that minute, at most 80 cents, hold, Mar 19 to Aug 31. Passes if above zero with the whole 95% range.
  **Expected:** (1) nothing; (2) -2 to +1 cents on about 1,500 buys, a range of about 2.5 cents to each side.
- **R14f, is it delta at all?** After a rise of some hours the price tends to come back a little, and delta rises with the price. The same straight model on the six price moves alone, and on moves and delta together, learned on 2021 to 2024. **Expected:** the moves alone do as well. This explains R14a and decides nothing.
**What ends it:** if neither (1) nor (2) passes, long-run delta is closed in this form for the bot and for strategy two.

**Result of R14e and f (Jan 1 2027, 4:22 PM Central).** `results_data/r14_open.json`, `python -m research.lab.r14_delta open`.
- R14e 1: error beside Kalshi's first price -1.8 ten-thousandths (-4.3 to +0.9) on 11,625 windows. **Ends.**
- R14e 2: strongest tenth, number's side at 51.3 cents on average: won 54.5, needed 52.9, **+1.5 cents (-0.5 to +3.6) on 1,515 buys. Not shown either way.** Not a judge: the other side in the same windows lost 6.1, and the number's side in every window lost 1.4.
- R14f: the six price moves alone are right 51.4 in 100, delta alone 51.0, both 51.0. So most of it is the old habit that a rise of some hours comes back a little. Only in the strongest tenth is delta not worse (53.1 against 52.3).

By the line above this closes long-run delta. One thing speaks for a last check: 1,515 buys cannot show an effect of 1 to 2 cents, and the same rule can be scored on windows it has never touched.

**Counted again (Jan 1 2027, 4:27 PM Central)** by a helper that had only the description and wrote its own code: 50.97 in 100 (50.58 to 51.37) on 58,368 windows, strongest tenth 53.1, and +1.53 cents (-0.45 to +3.60) on the same 1,515 buys. Same answers; no look ahead found. Seen by the helper afterwards, not a judge: the gain sits in the buys above 50 cents (+4.0 on 813), at 50 cents or less it is -1.4 on 702; five days out of 144 carry two thirds of it.

## R14g: the same rule on windows it never touched (rule written Jan 1 2027, 4:22 PM Central, before loading any of these prices)
**Nothing is changed or chosen again:** the model of 2021 to 2024, its limit for the strongest tenth, the end of the window's first minute, at most 80 cents, held. Each coin uses its own delta and its own price moves in Bitcoin's model.
- Bitcoin, last winter: Dec 10 2025 to Mar 18 2026 (opened here for this rule; strategy two was scored there before, this rule not).
- Ethereum, Solana and XRP: Mar 19 to Aug 31 2026, never used in this folder for a money test. Only the windows the rule picks are loaded, about 4,700.
**Judge, one number:** all of it together, cents a contract after fees, whole days drawn again. **Passes** if the whole 95% range is above zero and a buy one minute later is still above zero. Shown beside it: each market alone.
**Expected:** -1.5 to +1 cents; the coins cost more to buy. About 5,500 buys, a range of about 1.3 cents to each side.
**What ends it:** a miss closes long-run delta for good in this form, without a count on new windows. A pass is a lead after nine tries: counted silently on new windows, never shown as a signal before that.

**Result of R14g (Jan 1 2027, 7:30 PM Central): lost.** `results_data/r14_last.json`, `python -m research.lab.r14_last`. All of it together **-1.7 cents (-3.0 to -0.2) on 5,113 buys**, won 51.6, needed 53.3; a minute later -1.1 (-2.5 to +0.4) on 5,018.

| Market | Buys | Cents, whole 95% range |
|---|---|---|
| Bitcoin, Dec 10 to Mar 18 | 921 | -3.0 (-5.7 to -0.1) |
| Ethereum, Mar 19 to Aug 31 | 1,433 | +0.4 (-2.0 to +3.1) |
| Solana, Mar 19 to Aug 31 | 1,535 | -1.6 (-3.7 to +0.5) |
| XRP, Mar 19 to Aug 31 | 1,224 | -3.2 (-5.4 to -0.9) |

The +1.5 on Bitcoin from March to August was luck or is gone. By the line above, **long-run delta is closed for good in this form**: no count on new windows, nothing in the bot, nothing in strategy two.

## R15: paid for waiting (rule written Jan 1 2027, 7:26 PM Central, after one look at the books, before any fill was counted)
The owner, Jan 1, 7:17 PM Central: profit comes before everything else. Kalshi pays ordinary members whose orders wait near the best price ([rules](https://help.kalshi.com/en/articles/13823851-liquidity-incentive-program): one look at the book each second, each side's pool shared by size, half the credit for each cent behind the reference price). None of it is paid on 15-minute markets. In crypto it is 14 markets "will Bitcoin hit 25,000 or 40,000 by a date" and one other, $14 a day each. A waiting order pays no fee there.
**Seen before writing this, one minute, 7:20 PM:** 100 contracts more at the reference price would have earned 2 to 89 cents a day on one side, mostly about 11, with $2 to $98 tied up.
**Question.** Is anything left after the bad fills? A waiting order is filled mostly when the price is about to run through it.
- **Income:** the books once a minute from Jan 1, 7:24 PM Central (`r15_books`), at least 5 whole days, 100 contracts on each side at the reference price, counted only while both sides hold the target size.
- **Cost of fills:** Kalshi's own trade list of the same markets up to Dec 31. The order stands at the best bid of five minutes ago (a person does not follow faster), 100 contracts a side a day at most. Cautious: filled only when a trade goes through the price. Hopeful: also at the price. A filled contract is worth the middle price 24 hours later.
**Judge, one number:** income minus cautious cost, dollars a day for all 14 markets, whole days drawn again. **Passes** if the whole 95% range is above zero and it is at least $1 a day for each $500 tied up. Less than that is too small to bother with.
**Expected:** income of about $4 a day for about $1,300 tied up, fills costing about as much. Nothing left.
**What ends it:** a miss ends it in this form. It is a side question: it does not help anyone read a 15-minute window.

**Result of R15 (Jan 1 2027, 7:35 PM Central): ends early, the bad fills cost more than three times what the reward pays.** `results_data/r15_wait.json`, `python -m research.lab.r15_wait`.
- Fills, Dec 4 to Dec 31, the 14 markets: about 630 contracts a day, -2.5 cents each after 24 hours, **$15.9 lost a day (6.2 to 27.2)**, worst day $106. Filled more kindly: $14.2 a day (4.2 to 26.2).
- Income on Jan 1, 7:24 to 7:34 PM: $4.5 a day for all 14.
- The five days of books were not waited for: the mild end of the cost is already above the income. The income is from ten minutes only, so its exact size is not known; it would have to be 3 to 4 times larger.
