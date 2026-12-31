# V01 pairs, tuning and ML (V01-22 to 32)

Transcripts read in full. Chapters 8, 9 and 10 read in full, with their saved outputs. No code was run.

## What it teaches
Cointegration against correlation, ADF and Engle-Granger tests, z-score entry and exit. Bayesian optimisation with a Gaussian process and acquisition functions. SVR, random forest and a small neural net. Mean-variance choice and "predict then optimise".

## Useful moments
- V01-23 [10:37] entry at 2; [11:39] exit inside 1.
- V01-24 [00:02] a parameter set should hold over several periods.
- V01-25 [01:09] the objective is noisy.
- V01-27 [06:39] overfitting.
- V01-29 [15:48] today's position earns tomorrow's return.
- V01-30 [01:07] strategy as a black box.
- V01-31 [07:26] lower error did not give higher return.
- V01-32 [13:49] train forecasts for the decision.

## Wrong or missing
- Chapter 9: pair picked and hedge ratio fitted on the whole test year. No costs. About 14.1% gain is in-sample. Running ADF on fitted residuals overstates significance.
- Chapter 8: thresholds tuned and scored on the same year. There is no test period at all. Best mean Sharpe about 2.79 against 2.47 for random search. Neither says anything about the future.
- Chapter 10: the target is today's spread. The inputs include today's returns and an average that contains the target. That is a label leak, not a forecast.
- Chapter 10 also scales the actual spread with statistics of test predictions across the whole year. Models only change those two numbers. Returns are gross, and only cancel because the legs are opposite.
- V01-23 says stationary residuals are normal (false) and puts 5% in each 1.96 tail (it is 2.5%).
- V01-29 reads a p-value as the chance the null is true.

## What we can test
- E20 and E07 (our inference; no crypto evidence in these lectures): BTC against ETH gap, with hedge ratio and z-score fitted on past data only. Ask whether it adds to E02, not whether it makes money alone.
- E14: random search first, Bayesian search only if it saves runs. Score on walk-forward folds with a sealed last period. Log every trial.
- E15: rerun the whole search on permuted outcomes and compare the best scores.
- E12 and E13: a leak check that no input uses data at or after the decision time.
- E18: compare picking models by log loss with picking by net profit after fees.

## Do not copy
- Full-sample fitting, same-period tuning, or same-time targets.
- Cross-validation without time order.
- The notebook code.
