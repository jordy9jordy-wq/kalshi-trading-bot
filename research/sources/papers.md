# Papers and official pages (P01 to P23)

Web text was read through a page reader that returns summaries, not raw text. "Full" below means the whole document was requested that way. 40 web calls used.

**P01 Cont, Kukanov, Stoikov (full).** Order flow imbalance explains price changes (mean R2 65%). 50 US stocks, April 2010, 10 seconds. It is same-interval, not a forecast. For us it is a feature idea only.

**P02 Gould, Bonart (full).** Queue imbalance predicts the next mid move. 10 Nasdaq stocks, 2014, one tick ahead. Our inference: it may help time a Kalshi entry, not call settlement. The paper only covers stocks.

**P03 DeepLOB (full).** CNN-LSTM on books; 70% accuracy at 20 events on LSE, smoothed labels, no costs. A net at 15 minutes has far fewer samples.

**P04 Makarov, Schoar (abstract copy; DOI blocked).** Which bitcoin venue leads changes over time. Sample and horizon not read. Re-estimate venue weights (E07).

**P05 Alexander et al. (abstract).** Limit orders and cancels carry more price discovery than market orders on Coinbase and Binance. Horizon not stated. Record cancels, not only trades.

**P06 Engle, Granger (abstract; PDF unreadable).** Cointegration and error correction on macro series. No intraday evidence. Weak case for E20.

**P07 Gatev et al. (abstract).** Stock pairs, daily, 1962 to 1997, up to 12% a year. A spread trade does not map to one binary.

**P08 Moskowitz et al. (abstract copy).** Momentum over 1 to 12 months in 58 futures. Says nothing about 15 minutes.

**P09 Snoek et al. (abstract).** Bayesian tuning. Use only with a fixed trial budget, and count trials in E15.

**P10 (blocked).** Nothing was retrieved. Title unknown.

**P11 Gneiting, Raftery (most of full text).** Brier and log score are strictly proper. Use both against the market mid on held-out windows.

**P12 Politis, Romano (abstract copy; DOI blocked).** Stationary block bootstrap. Use it for intervals, since neighbouring windows depend on each other.

**P13 PPO (abstract).** Game and robot benchmarks. One binary reward per window makes an RL gate easy to overfit.

**P14 CQL (abstract).** Offline RL. Our logs do not show fills for actions never taken.

**P15 scikit-learn calibration (full).** Sigmoid for small samples, isotonic above about 1000. Fit on separate, later data.

**P16 Kalshi crypto help (full).** Settlement compares 60-second BRTI averages before close and before open. Ties and rounding are not addressed. Price the average (E02).

**P17 CF Benchmarks passthrough (full).** Tick BRTI history through signed requests, entitlement needed, about 4 requests a second at Basic. History depth not stated. This could replace exchange proxies.

**P18 Orderbook endpoint (full).** Yes bids and no bids only, current snapshot. Record depth ourselves.

**P19 Fees (web page and PDF, effective 7 July 2026).** Taker 0.07 x C x P x (1-P), maker 0.0175 times a multiplier that defaults to 0, rounded up. KXBTC15M not mentioned, so confirm it.

**P20 Burgi, Deng, Whelan (full).** Kalshi 2021 to April 2025: longshots overpriced, takers lose more, crypto slope steeper. Markets open under 24 hours are absent. Test calibration on 15-minute prices ourselves (E03).

**P21 Dai, Jia, Yu (most of full text).** Polymarket bitcoin: snapshot settlement drew last-10-second pushes at 5 minutes; 15 minutes showed little effect; averaging largely removed it. Supports trusting averaged settlement, with a last-minute flow check.

**P22 Bieganowski, Slepaczuk (full).** Boosted trees on Binance futures, 2022 to 2025, 3 seconds. Borrow purged walk-forward, not the edge.

**P23 Young, OpenMarket (full).** BTC 15-minute Polymarket, three months: model Brier 0.165 against market 0.163. The closest evidence to our question, and the market won. Expect E03 to be hard to beat.

## Across the set

Testable here: E02 with true BRTI, E03 recalibration, E05 and E06 from recorded books, E15 and E18 with block resampling and fees. None of the pages read shows an after-cost edge at 15 minutes.

Do not copy: same-interval fit presented as prediction, mid-price fills, smoothed labels, random splits, or horizons of seconds or months carried over to 15 minutes.

Seen in search results only, not opened: an SSRN paper on BTC order flow imbalance (abstract_id=7227998) and the GitHub repo jpak630/btc-binary-pricing. A ScienceDirect paper on Kalshi and Polymarket crypto markets was blocked.
