# Kalshi Trading Bot

Automated trading bot for [Kalshi](https://kalshi.com) prediction markets, targeting **15-minute price movement contracts** (`KXBTC15M`, `KXETH15M`). Monitors real-time price feeds from multiple exchanges plus Bybit futures (funding rates, liquidations) and Chainlink oracles, estimates settlement probability via an 18-signal heuristic model, identifies mispriced contracts, and executes trades with strict risk management.

**Multi-asset** · **Real-time dashboard** · **Paper & live modes** · **Fee-aware Kelly sizing**

![Dashboard](dashboard.jpg)

---

## Quick Start

### Prerequisites

| Requirement | Notes |
|---|---|
| **Python 3.11+** | `python3 --version` |
| **Kalshi account** | [kalshi.com](https://kalshi.com) |
| **Kalshi API key** | RSA key pair (see below) |

### Setup

```bash
# 1. Generate Kalshi API key
openssl genrsa -out kalshi_key.pem 4096
openssl rsa -in kalshi_key.pem -pubout -out kalshi_key_pub.pem
# Upload kalshi_key_pub.pem at kalshi.com account settings

# 2. Install
git clone <repo-url> && cd kalshi-btc-bot
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

# 3. Environment variables
export KALSHI_API_KEY_ID="your-api-key-id"
export KALSHI_PRIVATE_KEY_PATH="/path/to/kalshi_key.pem"

# 4. Run (paper mode, safe default)
kalshi-bot --dry-run
```

### Running Live

**Live trading does not work right now.** Kalshi removed the order endpoints this bot was written for, so `src/data/kalshi_client.py` has to be moved to the current ones ([create order](https://docs.kalshi.com/api-reference/orders/create-order-v2.md)) and tested on the demo environment first. No strategy here has shown a profit after fees yet, so there is no hurry.

```bash
kalshi-bot --mode live                                        # uses config/settings.live.yaml
kalshi-bot --mode live --max-exposure 50 --max-daily-loss 20  # tighter limits
```

### CLI Reference

| Flag | Short | Description |
|------|-------|-------------|
| `--config PATH` | `-c` | Settings YAML (default: `config/settings.live.yaml` with `--mode live`, otherwise `config/settings.yaml`). A missing file is an error |
| `--mode {paper,live}` | `-m` | Trading mode |
| `--log-level LEVEL` | `-l` | `DEBUG` / `INFO` / `WARNING` / `ERROR` |
| `--max-exposure $` | | Max total exposure |
| `--max-daily-loss $` | | Max daily loss |
| `--dry-run` | | Shortcut for `--mode paper` |

---

## How It Works

### Main Loop (every 4 seconds)

1. **Snapshot**: prices (Coinbase, with Kraken as backup), Kalshi order book, Bybit futures (funding, liquidations), Chainlink oracle
2. **Features**: 37 numbers per market, such as momentum over several time spans, order flow, volatility and funding
3. **Predict**: 18 weighted signals give P(YES), blended with the market's own price
4. **Edge**: the model's chance against the Kalshi price, minus fees
5. **Filter**: entry price, time in the window, price path, quality score
6. **Risk**: the checks listed below
7. **Execute**: a limit order sized with fractional Kelly
8. **Monitor**: take-profit, stop-loss and pre-expiry exits, every 10 seconds

Nothing is predicted or bought when the spot price is more than 20 seconds old. An order book that shows impossible prices, or whose feed has been quiet for 15 seconds, is thrown away and read again from Kalshi.

### Entry Price Rule

**The bot never buys above 50 cents**, whatever the strategy or side. This is `risk.max_entry_price` in both settings files. It is checked when a signal appears and again by the risk manager right before the order. Directional entries also have a floor of 40 cents (`strategy.min_entry_price`), so they happen between 40 and 50 cents. Trend continuation goes down to 30 cents, and market making has no floor.

### Strategies, in Priority Order

| Strategy | When | Notes |
|----------|------|-------|
| **Directional** | Model and market disagree by more than the edge threshold for 2 cycles in a row | BTC. ETH only when BTC is moving strongly the same way |
| **Trend continuation** | Minutes 0 to 4, after 2 or more windows settled the same way | Off. Assumes a 60% chance that the streak goes on; recorded results are near 45%. It lost about 9 cents per $1 on 122 paper trades |
| **FOMO** | Fading a one-sided crowd | Off |
| **Certainty scalp** | Last 4 minutes, market at 85% or more | Cannot trade under the 50 cent rule |
| **Settlement ride** | After minute 10, hold to the end | Buys the side the market already favors, so it cannot trade under the 50 cent rule |
| **Market making** | Spread of at least 5 cents (8 for ETH) | Resting orders. Runs beside the others, only on the opposite side of a directional signal |

Only the first match among the top five is used in a cycle.

### Time in the Window

| Phase | Minutes | Directional entries |
|-------|---------|---------------------|
| Observation | 0 to 2 | None |
| Confirmation | 2 to 4 | Only if price bounces back from an early overreaction |
| Active | 4 to 14 | Yes |
| Final | 14 to 15 | None |

Everything except market making pauses during quiet hours: 5 PM to 10 PM and midnight to 4 AM US Eastern.

### Exits

| Exit | Trigger |
|------|---------|
| **Take-profit** | Up 10 cents, then a 5 cent drop from the best price. A fixed target shrinks as time runs out |
| **Stop-loss** | Down 20% from entry (12% for directional), after at least 60 seconds. At once when the loss reaches a dollar cap: $20, or $10 for directional (live: $2 and $1) |
| **Pre-expiry** | 90 seconds before the end, if the loss is 3 cents or less per contract |
| **Settlement** | Held to the end |

A position that is up 15 cents or more in the last 3 minutes is held to settlement, unless it has already dropped 5 cents from its best price.

After a take-profit, directional entries in that market are blocked for 15 minutes. Market making and trend continuation may still enter it. Selling early costs the taker fee, and that fee is part of every recorded P&L.

### Risk Checks (all must pass)

1. Entry price at or below the cap
2. Balance above the minimum
3. Daily loss below the limit, and not too far below the day's best
4. Position in this market below its cap
5. Total exposure below its cap, counting orders still waiting to fill
6. Open positions below the limit
7. No cooldown after a run of losses
8. Trades today below the limit
9. 30 seconds since the last fill in this market
10. More than 60 seconds left

Today's P&L, trade count and loss streak are read back from the database at start, so a restart does not reset the daily limits. A strategy whose own closed trades lose money is cut to half size, then paused (see `scorecard` in the settings).

Sizes come from fractional Kelly, reduced late in the window and in high volatility, with a cap per order and per market and a minimum of 5 contracts (3 live).

---

## Dashboard

Real-time browser dashboard at `http://localhost:8080` via Server-Sent Events (SSE). It listens on this machine only (`dashboard.host`), and its paper-to-live switch is off unless `dashboard.allow_live_switch` is true, because the dashboard has no login.

**Summary bar** — Balance, Total P&L, Trades Today, Win Rate at a glance
**Per-asset tabs** — BTC/ETH with independent market, price, prediction, and edge panels
**Live data** — Countdown timer, price ticker with delta, signal bars, orderbook stats
**Positions** — Color-coded YES/NO with risk stats
**Settlements** — Compact inline badges showing recent market outcomes
**Trade history** — Per-asset with P&L coloring
**Features** — Collapsible feature grid
**Decision log** — Last 15 cycle decisions
**Pause** — Stops new entries and cancels waiting ones. Exits, price recording and predictions go on

---

## Configuration

Paper settings are in `config/settings.yaml`, live settings in `config/settings.live.yaml`. A setting name the bot does not know is an error, so a typo cannot be ignored quietly.

| Setting | Paper | Live | Description |
|---|---|---|---|
| `strategy.poll_interval_seconds` | `4` | `4` | Main loop interval |
| `strategy.min_edge_threshold` | `0.03` | `0.03` | Minimum edge after fees |
| `strategy.confidence_min` | `0.55` | `0.55` | Minimum model confidence |
| `strategy.min_entry_price` | `0.40` | `0.40` | Lowest entry price for directional entries |
| `risk.max_entry_price` | `0.50` | `0.50` | Highest entry price, every strategy (0 = off) |
| `risk.kelly_fraction` | `0.25` | `0.20` | Fraction of full Kelly |
| `risk.max_position_per_market` | `250` | `25` | Contracts per market |
| `risk.max_contracts_per_cycle` | `150` | `15` | Contracts per order |
| `risk.max_total_exposure_dollars` | `500` | `50` | Total money at risk |
| `risk.max_daily_loss_dollars` | `3000` | `30` | Daily loss stop |
| `risk.drawdown_limit_dollars` | `200` | `20` | Stop after falling this far from the day's best |
| `risk.max_spot_age_seconds` | `20` | `20` | No entries on an older spot price |
| `paper.realistic_fills` | `true` | | Paper orders fill only against real quotes |
| `scorecard.enabled` | `true` | `true` | Shrink or pause losing strategies |

### Per-Asset Config

```yaml
kalshi:
  assets:
    - series_ticker: "KXBTC15M"
      symbol: "BTC"
      primary_ws_url: "wss://ws-feed.exchange.coinbase.com"
      primary_symbol: "BTC-USD"
      secondary_ws_url: "wss://ws.kraken.com/v2"
      secondary_symbol: "BTC/USD"
    - series_ticker: "KXETH15M"
      symbol: "ETH"
      # ...
```

---

## Project Structure

```
├── config/
│   ├── settings.yaml              # Paper settings
│   └── settings.live.yaml         # Live settings
├── src/
│   ├── bot.py                     # Main orchestrator — 5 concurrent loops
│   ├── config.py                  # Pydantic settings with validation
│   ├── data/
│   │   ├── binance_feed.py        # WS price feeds (Coinbase/Kraken)
│   │   ├── binance_futures_feed.py # Bybit futures (funding rates, liquidations)
│   │   ├── chainlink_feed.py      # Chainlink on-chain oracle prices
│   │   ├── kalshi_client.py       # Kalshi REST client (markets, orders, balance)
│   │   ├── kalshi_ws.py           # Kalshi WS (orderbook deltas, fills)
│   │   ├── kalshi_auth.py         # RSA-PSS authentication
│   │   ├── data_hub.py            # Unified aggregator → MarketSnapshot
│   │   ├── market_scanner.py      # Active market discovery
│   │   ├── outcomes.py            # Records how each market settled
│   │   ├── time_profile.py        # Historical kline profiling
│   │   ├── database.py            # SQLite persistence (async)
│   │   └── models.py              # Data models (Tick, Snapshot, Order, etc.)
│   ├── features/
│   │   ├── feature_engine.py      # Snapshot → 37 features
│   │   └── indicators.py          # RSI, BB, MACD, ROC, VWAP
│   ├── model/
│   │   ├── predict.py             # Heuristic model (18 signals → P(YES))
│   │   ├── calibrate.py           # Probability calibration
│   │   ├── learning.py            # Fits weights from recorded outcomes (off)
│   │   └── train.py               # LightGBM training pipeline
│   ├── strategy/
│   │   ├── signal_combiner.py     # Signal prioritization + settlement ride + certainty scalp
│   │   ├── edge_detector.py       # Model vs market edge calculation
│   │   ├── fomo_detector.py       # Contrarian retail panic detector
│   │   ├── market_maker.py        # Spread capture strategy (per-asset min spread)
│   │   ├── trend_continuation_detector.py # Follow a streak of settlements
│   │   ├── fair_value.py          # Price of the 60-second settlement average
│   │   ├── wiki_blocklist.py      # Blocks strategies marked failed in the wiki
│   │   └── averager.py            # Adding to positions (off)
│   ├── risk/
│   │   ├── risk_manager.py        # Safety checks and daily limits
│   │   ├── position_sizer.py      # Fractional Kelly sizing
│   │   ├── strategy_scorecard.py  # Shrinks or pauses losing strategies
│   │   ├── trade_breakdown.py     # Results by price move and time of day
│   │   └── volatility.py          # Vol regime tracking
│   ├── execution/
│   │   ├── order_manager.py       # Order lifecycle (paper + live)
│   │   └── position_tracker.py    # Position state, exits, P&L
│   └── dashboard/
│       ├── server.py              # aiohttp SSE server
│       └── page.py                # Inline HTML/CSS/JS dashboard
├── backtest/
│   ├── data_collector.py          # Historical data collection
│   ├── backtester.py              # Strategy backtesting engine
│   └── analysis.py                # Performance analysis
├── scripts/                       # Utility scripts
├── data/                          # SQLite database + candle cache
└── pyproject.toml                 # Dependencies
```

---

## Database Schema

| Table | Purpose |
|-------|---------|
| `trades` | One row per buy and per exit. `pnl_dollars` on the exit is after both fees |
| `predictions` | Model predictions with features for backtesting |
| `outcomes` | Market settlement results |
| `ticks` | Raw price ticks for replay |
| `daily_summary` | Aggregated daily P&L |

---

## Optional Extras

```bash
pip install -e ".[ml]"        # LightGBM model training
pip install -e ".[backtest]"  # Backtesting visualization
pip install -e ".[dev]"       # pytest, mypy, ruff
```

## Testing

```bash
pytest tests/ -v
pytest tests/ --cov=src --cov-report=term-missing
```

## API References

- **Kalshi REST**: `https://api.elections.kalshi.com/trade-api/v2/`
- **Kalshi Demo**: `https://demo-api.kalshi.co/trade-api/v2/`
- **Auth**: RSA-PSS signatures (SHA256)
- **Docs**: [docs.kalshi.com](https://docs.kalshi.com)
