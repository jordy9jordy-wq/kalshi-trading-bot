## In plain words
- **The new forecast is right more often than the old bot: 70.1% against 66.7%.** That is 5.2% more right calls. The goal was 8%, so the goal is missed.
- **Most of that gain is the bot learning to trust Kalshi's price.** The old bot often says exactly 50%, and its chart indicators are a coin flip that pull it away from the price.
- **It is not better than Kalshi's price** (70.1% against 70.0%, and the chances are equally good). On the months it was built on it was a little better. On the unseen months that was gone.
- **It makes no money.** On paper it lost 1.9 cents a contract on the 3,963 windows, and made 0.2 cents on all 11,383, with a likely range from -1.0 to +1.4.
- **The goal was higher than it looked.** With 10 minutes left, 8% more than the old bot is 72.0% right. Kalshi's own price is right 70.0%. Meeting the goal means beating the market by 2 points on every window. None of the 34 tests and 60 settings came near that.

## What helped, what did not
| | Shown by |
|---|---|
| **Helped:** Kalshi's side where the old bot says exactly 50%: 66.7% becomes 69.3% | unseen windows |
| **Helped:** taking out the old bot's chart indicators: +1.8 points (+0.8 to +2.8) | E16, both periods |
| **Rejected:** a learner that decides when to buy | E17, lost to the fixed rule |
| **Rejected:** correcting Kalshi's price by its past hit rates | E03a, worse chances than the price itself |
| **Not shown either way:** futures order book, buying against selling, volume jumps, other coins, funding, highs and lows, the windows before, a small neural net, learning again every month | E04 to E13, E19 |
| **Could not be tested:** walls in the order book, Kalshi's own depth, single liquidations | no saved data for these months |

## One lead, not a proof
Buying only when the forecast beats price plus fee by 2 cents, with 10 minutes left: +3.7 cents a contract on the older months, +2.4 (+0.2 to +4.6) on the unseen ones.
It is one of 30 numbers we looked at, and paid one minute later it is +1.7 (-0.4 to +3.8). So it is counted on new windows, on paper, and judged at 1,000 buys. It buys 3 to 20 times a day.

## What you can decide
| Question | My pick |
|---|---|
| Use the new forecast for trading, paper or real? | **No.** As right as Kalshi's price is not enough to pay the fee |
| Change the old bot (Kalshi's side at 50%, no chart indicators)? | **Not for profit.** It would be right more often and still lose. Worth it only if you want its number on a screen to be less wrong |
| Keep counting on new windows? | **Yes.** It costs nothing and shows whether +5.2% and the lead hold. The first is judged after 2,400 windows, about Jan 26 |

Nothing was switched on. Any of these needs your yes.

## Limits
- The old bot was replayed, because it only ran from Dec 17. Four of its inputs have no history (0.145 of its weight). On the 541 windows it saved itself the gain is smaller and not shown: +2.2 points (-0.4 to +5.1).
- The old bot was replayed at 10 minutes left only. At the other times the new forecast is compared with Kalshi's price: equal at 12, 7 and 1 minutes left, slightly worse at 5 and 3.
- Money uses Kalshi's quoted price at the end of the minute. How many contracts were on offer is not known.
- One forecast takes about 5 thousandths of a second once its inputs are there. It has not run live.

## Undo
- The bot: nothing to undo. No file in `src/` or `config/` was changed, and nothing in them reads this folder.
- The page in the terminal: `python3 <package>/page/install.py --undo` puts the old page files back.
- The research: close the pull request, or delete the folder `research/`.

## Next step
Count, do not tune. The unseen months are used up, so any further change needs new windows. If one more idea is worth building, it is saving Kalshi's own order book and the futures book from today on:
that is the main group of inputs from your videos that could not be tested.

