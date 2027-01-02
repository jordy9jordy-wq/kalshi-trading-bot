# V01 order books (V01-04 to 06)

Transcripts read in full. Companion Chapter 2 notebook read in full.

## What it teaches
Price grid and order fields. Matching priority: price, then displayed, then arrival time. Market, limit and cancel orders. The book, spread, best bid and best ask, and how marketable a price is. Stop, stop limit, pegged, trailing and if-touched orders. Price impact of a large order, and order flow as buyer versus seller initiated trades.

## Useful moments
- V01-04 [07:29] order types and matching priority.
- V01-05 [05:28] best bid and best ask.
- V01-05 [09:46] how marketable a limit price is.
- V01-06 [03:14] a stop limit may never fill.
- V01-06 [11:55] price impact across two levels.
- V01-06 [14:02] order flow from buyer and seller initiated trades.

## Wrong or missing
- V01-05 [01:07] describes a buy limit order as a trigger that becomes a market order. That confuses it with a stop order.
- Spread width is tied loosely to volatility and liquidity.
- Order flow is asserted to move price, with no data, horizon or test. It counts trades, not volume.
- No depth imbalance, queue position, fees or adverse selection.
- Chapter 2 only draws a 10-level book. Its labels for mid price moves are shown, but no model is fitted. The data file is not in the repo.

## What we can test
- E04: signed taker volume on BTC spot and futures over the last 10 s, 60 s and 5 min, using only trades stamped before the decision time. Compare count imbalance with volume imbalance.
- E04: absorption, meaning heavy one-sided taker volume with little price change.
- E05: our own idea, not taught here: top-levels depth imbalance on Coinbase and on Kalshi.
- E06 and E18: record Kalshi spread and depth, and count a resting order as filled only when a real counterparty reaches it.

## Do not copy
- The definition of a limit order.
- Treating order flow direction as a proven signal.
- The notebook code.
