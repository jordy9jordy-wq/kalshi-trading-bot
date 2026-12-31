# What we found, and what you can decide

```
RESULT: PARTIAL IMPROVEMENT. +5.2% more right calls than the old bot, short of the 8% goal; +1.2% (+0.1 to +2.3) when its exact 50% calls are given Kalshi's side
Old bot: heuristic_v2 (commit 338b66b)   New forecast: blend-1 (locked in 48ed254)
Windows: Aug 31 2026 to Dec 29 2026, 3,963 matched windows, 10 minutes left, 99.1% of the draw
Old bot right: 66.7%   New right: 70.1%   (Kalshi's price on the same windows: 70.0%)
More right calls: +5.2%   Change: +3.5 points   95% range: +2.4 to +4.5 points
With its exact 50% calls given Kalshi's side: +1.2% (+0.1 to +2.3)
Goal: +8%, stretch +10%   Gap to the goal: -2.8 points of relative gain
Both right 2,480, only new 300, only old 162, both wrong 1,021
Chances: Brier 0.2192 -> 0.1952 (-11.0%), log loss 0.6299 -> 0.5714
Against Kalshi's price: +0.05 points of right calls (-0.19 to +0.29), error -0.8 ten-thousandths (-5.0 to +3.4)
Paper money (replay, not live): -$63.76 -> -$33.68; per window -1.61 -> -0.85 cents;
old bot when it buys only with an opinion, as it really does: -$48.79, -1.23 cents a window;
fees $21.34 on 1,734 trades; worst fall $41.17
```

## In plain words
- **The new forecast is right more often than the old bot: 70.1% against 66.7%.** That is 5.2% more right calls. The goal was 8%, so the goal is missed.
- **Almost all of that gain is trusting Kalshi's price.** Copying the price alone would have given 5.0%. Three quarters of the extra right calls (103 of 138) come from windows where the old bot said exactly 50%, which counts as YES. Give it Kalshi's side there and the gain is 1.2%.
- **It is not better than Kalshi's price.** On these 3,963 windows it is right 70.1% and the price 70.0%. On all 11,383 unseen windows it is 71.05% against 71.00%, and the chances are equally good. On the months it was built on its chances were a little better, its right calls were not. On the unseen months that was gone.
- **It makes no money.** On paper it made 0.2 cents a contract on all 11,383 windows, with a likely range from -1.0 to +1.4. On the 3,963 windows it lost 1.9 cents a contract. The old bot lost 1.8, or 2.7 if it buys only when it has an opinion (the number on the page). Which of the two loses less is not shown either way.
- **With your 50 cent rule:** 811 buys, +1.6 cents (-1.7 to +4.9). Not shown either way.
- **The goal was higher than it looked.** With 10 minutes left, 8% more than the old bot is 72.0% right. Kalshi's own price is right 70.0%. Meeting the goal means beating the market by 2 points on average. None of the 22 forecasts and 60 settings we scored came near: the best was 0.1 points above Kalshi.

## What helped, what did not
| | Test |
|---|---|
| **Helped:** Kalshi's side where the old bot says exactly 50%: 2.6 more right calls in every 100 windows (2.0 to 3.3) | both periods |
| **Helped, but it is mostly the same gain:** taking out the old bot's chart indicators, +1.8 (+0.8 to +2.8). After the fix above it adds only +0.2 (-0.6 to +0.9), not shown | E16 |
| **Rejected:** a learner that decides when to buy | E17, lost to the fixed rule |
| **Rejected:** correcting Kalshi's price by its past hit rates | E03a, worse chances than the price itself |
| **Rejected:** 60 other settings of the models | E14, none beat the simple average |
| **Not shown either way:** buying against selling and volume jumps (E04), futures order book (E05), Kalshi's own price moves (E06), other coins (E07), futures premium and funding (E08), trend from 10 seconds to 4 hours (E09), wildness and hour (E10), the windows before (E11), highs, lows and place in the range (E09a, E09b), a small neural net (E13), learning again every month (E19), Bitcoin against Ether and Solana (E20) | |
| **A little better on the building months, gone on the unseen ones:** all inputs together | E12 |
| **Could not be tested:** walls in the order book, Kalshi's own depth, single liquidations, a deep net on the full book | no saved data for these months |

The old bot's trading strategies (directional, market making) were not taken apart one by one. That needs the order book of every moment, which nobody saved. Only its forecast and its 18 signals were.

## One lead, not a proof
Buying only when the forecast beats price plus fee by 2 cents, with 10 minutes left: +3.7 cents a contract on the older months, +2.4 (+0.2 to +4.6) on the unseen ones. Three reasons to doubt it:
- It is one of 30 numbers we looked at, and we found it after the opening.
- Paid one minute later it is +1.7 (-0.4 to +3.8).
- **91% of those buys cost more than 50 cents, which your rule forbids.** At 50 cents or less there are 132 buys, +6.6 (-1.4 to +15.0): not shown.

So both versions are counted on new windows, on paper, and each is judged at 1,000 buys. It found about 20 buys a day in September and 3 a day in December, so that may take from three months to almost a year. The version at 50 cents or less takes far longer.

## What you can decide
| Question | My pick |
|---|---|
| Use the new forecast for trading, paper or real? | **No.** As right as Kalshi's price is not enough to pay the fee |
| Change the old bot to take Kalshi's side when it says exactly 50%? | **Not for profit.** With this and no chart indicators it would be right 69.5% and still lose 1.6 cents a contract. Worth it only if you want the number on a screen to be less wrong |
| Keep counting on new windows? | **Yes.** It costs no money and shows whether +5.2% holds. Judged after 2,400 windows, about Jan 26 |

Nothing was switched on. Any of these needs your yes.

## Limits
- **The old bot was replayed**, because it only ran from Dec 17. Eight of its 18 signals have no history (0.145 of its weight). The range +3.6% to +6.8% is for the replayed bot. Allowing for the difference to the real one, it is about 0% to 10%.
- On the 541 windows the real bot saved itself the gain is smaller and not shown: +2.2 points (-0.4 to +5.1). With Kalshi's side at exactly 50% the real bot was as right as the new forecast there (71.5% against 71.3%).
- The report says the old bot with an opinion lost 2.7 cents on 1,785 buys. The real bot is pickier: it only pays 40 to 50 cents, and 335 of those buys fit that (-3.4 cents, -9.4 to +2.5, not shown). So the money of the old bot here is a replay of its forecast, not of its trading.
- The old bot was replayed at 10 minutes left only. At the other times the new forecast is compared with Kalshi's price: equal at 12, 7 and 1 minutes left, slightly worse at 5 and 3.
- Money uses Kalshi's quoted price at the end of the minute. How many contracts were on offer is not known.
- One forecast takes 3 to 5 thousandths of a second once its inputs are there. It has not run live.

## The examples below
In all ten the old bot said exactly 50%, so they show that habit and little else. Here are some where it had an opinion. On those 3,508 windows the new forecast was right 69.9% and the old bot 68.9%: 1 more in every 100 (0.1 to 1.9).

| Opened, US Central | Old bot | New | Kalshi | Settled | Who was right |
|---|---|---|---|---|---|
| Oct 10, 6:00 AM | 50.3% | 30% | 38% | NO | new |
| Oct 2, 8:00 PM | 53.5% | 39% | 44% | NO | new |
| Nov 12, 8:45 PM | 42.5% | 56% | 52% | YES | new |
| Sep 20, 2:15 PM | 50.7% | 30% | 40% | YES | old bot |
| Oct 17, 3:45 PM | 52.6% | 36% | 43% | YES | old bot |
| Sep 18, 10:45 PM | 49.3% | 65% | 61% | NO | old bot |

In all three misses the price crossed the line after the forecast. The page lists more of both kinds under Windows, without the 50% ones.

## Undo
- The bot: nothing to undo. No file in `src/` or `config/` was changed, and nothing in them reads this folder.
- The page in the terminal: `python3 <package>/page/install.py --undo` puts the old page files back.
- The research: close the pull request, or delete the folder `research/`.

## Next step
Count, do not tune. The unseen months are used up, so any further change needs new windows. If one more idea is worth building, it is saving Kalshi's own order book and the futures book from today on:
that is the main group of inputs from your videos that could not be tested.

## Five wrong calls it fixed
| Opened (Central) | Settled | Old bot | New | Kalshi |
|---|---|---|---|---|
| Oct 19, 12:00 AM | NO | 50% | 1% | 2% |
| Dec 16, 3:15 AM | NO | 50% | 2% | 2% |
| Nov 16, 2:00 AM | NO | 50% | 2% | 3% |
| Dec 13, 4:00 AM | NO | 50% | 3% | 3% |
| Dec 24, 12:45 AM | NO | 50% | 3% | 4% |

## Five new mistakes it makes
| Opened (Central) | Settled | Old bot | New | Kalshi |
|---|---|---|---|---|
| Dec 11, 7:00 AM | YES | 50% | 13% | 15% |
| Dec 22, 4:15 AM | YES | 50% | 16% | 17% |
| Oct 5, 3:15 AM | YES | 50% | 17% | 20% |
| Sep 10, 6:00 AM | YES | 50% | 17% | 21% |
| Oct 31, 5:15 PM | YES | 50% | 17% | 22% |

Ten of each, with the price line and the reason, are on the page under **Windows**.
