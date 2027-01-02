# V01 futures (V01-14 to 17)

Transcripts read in full. Chapter 3 notebook only scanned.

## What it teaches
Forwards and futures, clearing house, initial and maintenance margin, daily mark to market. No-arbitrage pricing: forward price equals spot compounded at the risk-free rate, plus storage cost, minus convenience yield. Contango, backwardation and convergence at delivery.

## Useful moments
- V01-14 [05:20] margin and daily settlement.
- V01-15 [04:13] margin call example.
- V01-16 [07:27] forward price from no-arbitrage.
- V01-16 [12:55] storage cost and convenience yield.
- V01-17 [01:04] backwardation.
- V01-17 [03:15] convergence to spot.

## Wrong or missing
- V01-15 tops the margin account back to the maintenance level. V01-14 [06:26] says it returns to the initial margin. The two disagree.
- V01-14 mentions decentralised futures exchanges, probably a slip or a caption error.
- The derivation in V01-16 is hard to follow and has no frictions.
- V01-17 reads curve shape as a bullish or bearish view, with no evidence.
- No perpetual futures, funding rate, open interest or liquidations. Those are the futures inputs that matter for BTC.
- No data and no test of any forecast.

## What we can test
- E08: perpetual premium over spot, and its change over the last 1 to 15 minutes. For dated futures, divide the basis by time to expiry first.
- E08: check whether the premium adds anything to a fair value built from spot distance, time and volatility (E02). Use a later untouched period.
- E08 and E20: which moves first in one-second data, futures or spot.

## Do not copy
- Reading contango as a price forecast.
- The margin top-up rule as told in V01-15.
- Carry formulas as a 15 minute signal. The carry over 15 minutes is tiny.
