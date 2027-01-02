# V01 trend and momentum (V01-11 to 13, 19 to 21)

Transcripts read in full. Notebook chapters 5, 6 and 7 read in selected cells. No code was run.

## What it teaches
Simple and exponential moving averages. A short versus long average crossover for long or short positions. Cross-sectional momentum: rank stocks on six month return, buy the top fifth, short the bottom fifth. Maximum drawdown from a running peak.

## Useful moments
- V01-11 [09:20] exponential average and its alpha.
- V01-11 [13:37] crossover signal.
- V01-12 [06:30] formation and evaluation periods.
- V01-13 [01:10] drawdown definition.
- V01-13 [06:29] drawdown depends on outliers and sampling frequency.
- V01-20 [04:22] strategy return as signal times log return.
- V01-21 [09:48] quintile ranking.

## Wrong or missing
- No trading costs or borrow costs anywhere.
- V01-20: one stock, one falling year. The notebook shows about +7.1% against -25.2% for buy and hold. The notebook shifts the averages by one day. The speech does not mention it.
- Chapter 7 repeats the backtest with no shift. The signal uses today's close and earns today's return. That is look-ahead. Its Sharpe of about 1.0 against -1.06 cannot be trusted.
- V01-21: the Dow members are today's list (survivorship), with one test month and six stocks per side. The notebook shows about 1.6% against -4.1% for the index. The two books carry different market risk.

## What we can test
- E09: moving average gaps and path efficiency at 1, 5, 15 and 60 minutes, built only from data before the decision time.
- E15: a timing test for every feature. Shift it one step later and one step earlier. A result that depends on the earlier shift is leaking.
- E18: drawdown on the net profit series, with a block bootstrap range.
- E07: rank BTC's recent move against other coins. This is a small borrowing from the ranking idea.

## Do not copy
- Same-bar signal and return.
- Current index membership for past tests.
- Judging a rule on one asset and one period.
