# V01 basics (V01-01 to 03, 07 to 10, 18, 33, 34)

Liu Peng, "Quantitative trading strategies". Transcripts read in full. Videos not watched. Caption stamps are about one per minute.

## What it teaches
Model workflow (inputs, labels, loss), asset classes, payoffs and market structure. Python, pandas and plotting. Simple and log returns, compounding, variance, annualisation and Sharpe ratio. The idea of trend following. A midterm review covers order book fills, order types, moving averages, portfolio variance and drawdown.

## Useful moments
- V01-01 [06:23] input and label workflow.
- V01-07 [07:29] "one plus return" form and compounding.
- V01-10 [09:39] features that work on one asset may fail on another.
- V01-33 [02:07] log returns add across periods.
- V01-34 [12:59] a limit buy fills only the depth inside its price.
- V01-34 [30:50] a market order walks two price levels.
- V01-34 [40:34] update a rolling average from the new and dropped points.

## Wrong or missing
- No forecasting evidence, no holdout, no costs.
- V01-07 annualises with 252 days and assumes independent, normal returns. BTC trades all week.
- V01-08 annualises a few weeks of data, which is unstable.
- V01-33 argues risk aversion from the shape of the log curve. The argument is loose.
- Nothing on binary payoffs or on settlement by an average.

## What we can test
- E18: fill a Kalshi order by walking the recorded book level by level. Leave the unfilled part unfilled. Compare net results with a best-price fill.
- E09: log returns over several past-only windows as features.
- E18: report maximum drawdown and net profit per trade, not only hit rate.

## Do not copy
- Daily annualisation constants.
- The assumption of no market impact, stated in the V01-34 review, when depth is thin.
- Any notebook code. The licence is personal use only.
