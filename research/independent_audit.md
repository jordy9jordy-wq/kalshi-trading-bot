# Separate reviews of this work

## Who looked
| Reviewer | When | State |
|---|---|---|
| Three fresh Claude reviewers, each with its own part. They got the code, not our conclusions, and were asked to prove it wrong | Dec 31 2026, 1:20 to 1:32 AM Central, **before** the unseen windows were opened | done, 26 findings |
| Three more fresh Claude reviewers, who had not seen the first round. They worked the result out again from the raw files with their own code, and read every document and every part of the page | Dec 31 2026, 2:10 to 2:25 AM Central, **after** the opening | done, about 30 findings |
| Codex on the owner's Windows desktop | asked Dec 31 2026, 1:17 AM Central | not started by the time of the opening: the computer was asleep. The job waits there |

None of the reviewers could open the unseen windows. Three reviewers of one family of models can share a blind spot; that is why Codex was asked as well.

## What they found, and what was done
"Would change the conclusion" means it could have, if nobody had seen it before the opening.

| # | Finding | How serious | What was done |
|---|---|---|---|
| 1 | The unseen windows could be opened while the old bot was replayed on only 8% of the drawn windows. The one look would have been wasted | would change the conclusion | **Fixed.** Below 95% it refuses. Tested |
| 2 | The verdict sentence and the first page did not say how much of the gain comes from counting an exact 50% as YES | would change the conclusion | **Fixed.** Every verdict names the reading that is kindest to the old bot. Tested |
| 3 | The money rule let the old bot buy on a plain 50%. The running bot buys nothing then. On 1,736 older windows half of its buys were of that kind and its loss looked twice as large | changes a number | **Fixed.** Both ways are shown, and the gate must hold against both |
| 4 | Coverage was divided by the whole draw and not by the windows the old bot covers | changes a number | **Fixed** |
| 5 | The promised comparison with the bot's own saved forecasts was missing | changes a number | **Fixed.** It is in the opening script and in the report |
| 6 | The check of the replay had used the bot's saved inputs, and gave no range | changes a number | **Fixed.** From public data: same side 84.8%, right 69.1% against 69.1%, room of about 3 points either way |
| 7 | Quiet windows with fewer than 700 trades were dropped against the rules (about 5 of 4,000) | wording | **Fixed.** They are kept |
| 8 | On real trades with a flat price the replay and the bot rounded differently (3.0% of windows, 5 sides of 1,763) | wording | **Fixed for the largest part.** Now 1.7% of windows, 2 sides of 1,348. The rest is the bot's own cache |
| 9 | The running bot changed two weights that the replay does not change (Chainlink, time of day) | changes a number | **Written down.** Both make the old bot worse, so the replay is kind to it |
| 10 | The replay holds the outside inputs still for 26 cycles; two small errors cancel in how often it says exactly 50% | changes a number | **Written down.** The reading that is kindest to the old bot takes this away |
| 11 | One input was filled with a middle value of the whole file for Jun 29 2026. Our own test had missed it | changes a number | **Written down, not changed.** The forecast moves by at most 0.0003, no side changes, no unseen window |
| 12 | The futures book is missing for two days in October 2026 | wording | **Written down** |
| 13 | The answers, the replay and the code of the verdict were not hashed | wording | **Fixed.** They are sealed before the opening |
| 14 | "Runs only once" depended on a file written at the very end | wording | **Fixed.** A mark is written before the first result is read |
| 15 | The counter for new windows could be aimed at unseen days. It had been tried on Dec 28 and 29 | wording | **Fixed and told** in the protocol. No score was read |
| 16 | The luck check repeated the 17 models of the ladder, not the 60 random settings, and our text said "the whole search" | wording | **Text fixed.** The reviewer ran the 60 settings on two shifts: best -0.5 and -0.1, against our -7.1 |
| 17 | A clearly worse result would have been called "not shown to be better" | wording | **Fixed** |
| 18 | Quotes were rounded to whole cents in the count on new windows and in the lists | changes a number | **Fixed** |
| 19 | The count on new windows did not show the number it is judged by | wording | **Fixed** |
| 20 | One result in the list of tests was typed by hand and named the wrong command | wording | **Fixed.** `python -m research.lab monthly` makes it |
| 21 | Ranges of the groups used fewer draws than promised | changes a number | **Fixed** |
| 22 | The fee is not rounded up to a hundredth of a cent | wording | **Written down.** $0.26 on $86.64 over 5,548 trades |
| 23 | "The look-back is about 5 minutes on a normal day" holds for late December only | wording | **Text fixed** |

(Three findings were named by two reviewers.)

## What they checked and found right
- All 77 inputs of five older windows, worked out again by hand from the raw files: 385 numbers, no difference.
- The time stamps of every raw file, against each other. Kalshi's one-minute quote ends exactly at the decision second.
- The answer key, the month folds with their one-day gap, and that dropped windows do not depend on the result.
- All 18 old signals, formula by formula, and the real program run on 1,763 older windows with real trades.
- The day bootstrap against a slow version and against the textbook; it held the true value in 93% of 300 made-up cases.
- Twelve made-up trades by hand, to the last digit. The 50 cent cap from 1 to 99 cents.
- No script used the unseen windows for a choice.

## Where we did not agree
- A reviewer wanted the fee rounded up. Kalshi rounds the fee of a whole order, not of each contract, so for more than one contract the true number lies between the two. We kept the formula of the protocol.
- A reviewer called the leak of Jun 29 a true look-ahead. It is one. We did not train the model again, because that would be a new model after the lock for a change of 0.0003.

# Second round, after the opening

## What they worked out again
- Every headline number of the 3,963 windows from the raw files, with separate code: right calls, both ranges, the exact test, Brier and log loss, the 50% readings, all six times, money and fees. **All equal.**
- The draw: the 4,000 windows are the first 4,000 of a list shuffled before anything was scored, and the replay ran on all of them.
- The order of the commits: rules, then the model, then the seal, then the opening.
- 1,372 numbers on the page against the files: 1,367 equal, 5 differ in the last digit by rounding.
- No private trade, name or key is in the folder.

## What they found, and what was done
None of these changes the main result. The first four changed what we say about it.

| # | Finding | What was done |
|---|---|---|
| 1 | The lead (test E21) mostly buys above 50 cents: 91% of the unseen buys. The owner's rule forbids that. At 50 cents or less it is not shown | **Said in every place.** The version at 50 cents or less is counted beside it |
| 2 | The gain was explained too kindly: copying Kalshi's price alone gives 5.0% of the 5.2% | **Rewritten** |
| 3 | Taking out the chart indicators was listed as its own gain. After the 50% fix it adds +0.2 (-0.6 to +0.9) | **Rewritten**, test E16 too |
| 4 | The report says the old bot "only with an opinion" buys as the running bot does. The running bot also has price and edge limits; 335 of 1,785 buys fit the price | **Corrected in the decision note.** The report itself was made by sealed code and is left as it was made |
| 5 | The range +3.6% to +6.8% is for the replayed bot. Against the real one it is wider, about 0% to 10% | **Said** in the note and on the page |
| 6 | The new forecast loses more per buy than the old bot (-1.9 against -1.8 cents). It lost fewer dollars because it buys half as often | **Said** |
| 7 | "3 to 20 buys a day" were monthly averages | **Rewritten** |
| 8 | On the 541 windows the real bot saved, it was as right as the new forecast once its 50% answers take Kalshi's side | **Said** |
| 9 | Twelve sources in the list named the luck check or the pairs test wrongly | **Corrected** |
| 10 | "On the building months it was a little better than Kalshi's price": its chances were, its right calls were not | **Corrected** |
| 11 | All ten example windows are 50% answers | **Said**, with six others in the note. The page lists the others |
| 12 | The list of tests had no limits and no hashes, the files of forecasts had no hashes and no list of columns | **Added.** See `prediction_files.md` |
| 13 | No test for the settlement average, for inputs that see the future, or for missing numbers on the page | **Added** |
| 14 | The strategies of the old bot were not taken apart, and nobody said so | **Said** |
| 15 | Page: Money, unseen windows, 1 minute left broke, and kept the old numbers on screen | **Fixed.** A part that fails now says so |
| 16 | Page: "It moved off Kalshi's price mostly because of X" named an input that pushed the other way in about a quarter of the windows | **Taken out** |
| 17 | Page: in the bot's own log, the reasons came from the replay, beside a number the bot saved. They differ in 37 windows | **Fixed.** No reasons are shown there |
| 18 | Page: the 8% goal was shown for slices and other periods too | **Fixed.** Only for the one result it was set for |
| 19 | Page: the profit of the new forecast changed with the choice "Against" | **Fixed.** All windows are the main number, the shared ones stand beside it |
| 20 | Page: the 50 cent rule was not mentioned on the Money page | **Added,** with its own number |
| 21 | Page: "Twice the fee" is also a pickier rule, so it looked better than the normal fee | **Renamed,** with the number of buys |
| 22 | Page: the luck check and the learning curve did not say that they are about the building period | **Added** |
| 23 | Page: on a phone the names lay over the chart and a tab was out of sight | **Fixed** |
| 24 | Smaller wording: time zones, 3 to 5 thousandths of a second, an eighth of Kelly, momentum 74.8% and 72.5% | **Corrected** |

The Codex review will be added here when the desktop is awake.
