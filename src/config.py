"""Typed configuration for the Kalshi BTC trading bot."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator


class SettingsModel(BaseModel):
    """Base for every settings block. A misspelled setting is an error, not ignored."""

    model_config = ConfigDict(extra="forbid")


class AssetConfig(SettingsModel):
    series_ticker: str        # "KXBTC15M" or "KXETH15M"
    symbol: str               # "BTC" or "ETH"
    primary_ws_url: str       # Coinbase WS for this asset
    primary_symbol: str       # "BTC-USD" or "ETH-USD"
    secondary_ws_url: str = ""
    secondary_symbol: str = ""
    chainlink_contract: str = ""
    chainlink_rpc_url: str = ""


class KalshiConfig(SettingsModel):
    api_key_id: str = ""
    private_key_path: str = ""
    series_ticker: str = "KXBTC15M"
    rate_limit_ms: int = 100
    assets: list[AssetConfig] = []
    # Read public market data without a key (paper only). The bot then holds no key at
    # all, so it cannot place an order. Books come over REST: the socket needs a key.
    public_data_only: bool = False

    @property
    def base_url(self) -> str:
        return "https://api.elections.kalshi.com/trade-api/v2"

    @property
    def ws_url(self) -> str:
        return "wss://api.elections.kalshi.com/trade-api/ws/v2"


class BinanceConfig(SettingsModel):
    ws_url: str = "wss://stream.binance.com:9443/ws/btcusdt@trade"
    symbol: str = "BTCUSDT"


class SecondaryFeedConfig(SettingsModel):
    enabled: bool = True
    ws_url: str = "wss://ws.kraken.com/v2"
    symbol: str = "BTC/USD"


class AveragingConfig(SettingsModel):
    enabled: bool = True
    discount_tiers: list[float] = [0.10, 0.20, 0.35]  # % below avg entry
    size_multipliers: list[float] = [1.0, 1.5, 2.0]    # multiplier per tier
    max_adds_per_position: int = 3
    min_time_to_expiry_seconds: float = 120.0
    momentum_threshold: float = 0.003  # magnitude to consider "strong" momentum
    dead_zone: float = 0.02  # buffer around 0.50 for thesis check


class StrategyConfig(SettingsModel):
    # "classic" = the strategies below, by priority. "value_hold" = strategy two and
    # nothing else (src/strategy/value_hold.py, rules in research/strategy_two.md).
    # Paper only: TradingBot refuses it in live mode.
    profile: Literal["classic", "value_hold"] = "classic"
    value_hold_forecast: str = "config/strategy_two_forecast.json"
    value_hold_margin: float = 0.02  # Dollars a side must be worth above price plus fee
    # Buy only the side Kalshi's price favors. It costs over 50 cents by its nature, so with
    # risk.max_entry_price at 0.50 this buys next to nothing
    value_hold_favorite_only: bool = False
    # Offer the buyer's price this long, then pay the seller's. 0 = pay at once
    value_hold_wait_seconds: float = 5.0
    value_hold_contracts: int = 40  # The same for every buy: $20 at most under a 50 cent cap
    poll_interval_seconds: float = 4.0
    min_edge_threshold: float = 0.03
    max_edge_threshold: float = 0.25
    confidence_min: float = 0.55  # Minimum model confidence to trade
    directional_max_spread: float = 0.15  # Skip directional trades when spread > this
    directional_min_depth: int = 5  # Require at least this many contracts in orderbook
    use_statistical_fair_value: bool = True  # Use fair value when orderbook is thin
    thin_book_edge_multiplier: float = 1.5  # Require 1.5x edge on thin orderbooks
    directional_enabled: bool = True
    use_market_maker: bool = True
    # Failed-strategy blocklist from a frozen snapshot of the second-brain wiki.
    # Off by default. On, the strategies the snapshot lists cannot open new positions.
    wiki_blocklist_enabled: bool = False
    wiki_blocklist_snapshot: str = "config/wiki_blocklist/2026-12-18.json"
    mm_min_spread: float = 0.05
    mm_max_spread: float = 0.30
    mm_max_inventory: int = 20  # Stop MM when holding this many contracts
    use_time_profiles: bool = True
    time_profile_lookback_days: int = 30
    # FOMO exploitation parameters
    fomo_enabled: bool = True
    fomo_min_divergence: float = 0.18
    fomo_edge_threshold: float = 0.06
    fomo_momentum_min_magnitude: float = 0.003
    fomo_momentum_consistency_required: bool = True
    fomo_max_implied_prob: float = 0.85
    fomo_min_implied_prob: float = 0.15
    fomo_min_confidence: float = 0.70
    fomo_min_score: float = 0.50
    fomo_max_bet_dollars: float = 2.00  # Max dollar exposure per FOMO trade
    fomo_min_entry_price: float = 0.10  # FOMO-specific floor (lower than global)
    # Stop-loss parameters
    stop_loss_enabled: bool = True
    stop_loss_pct: float = 0.35  # Exit when loss > 35% of entry price
    stop_loss_min_bid: float = 0.05  # Don't sell if bid is below $0.05
    stop_loss_min_hold_seconds: float = 60.0  # Minimum hold before SL can trigger
    stop_loss_max_dollar_loss: float = 2.0  # Cap absolute loss per position
    # Take-profit parameters
    take_profit_enabled: bool = True
    take_profit_min_profit_cents: float = 0.10
    take_profit_min_hold_seconds: float = 20.0
    take_profit_time_decay_start_seconds: float = 300.0
    take_profit_time_decay_floor_cents: float = 0.05
    take_profit_cooldown_seconds: float = 900.0  # Block re-entry after TP for rest of window
    # Trailing take-profit: ratchet exit price up as position gains
    trailing_take_profit_enabled: bool = True
    trailing_take_profit_activation_cents: float = 0.08  # Profit needed to activate trailing
    trailing_take_profit_drop_cents: float = 0.05  # Exit when price drops this much from peak
    # Pre-expiry exit: sell before settlement instead of gambling
    pre_expiry_exit_enabled: bool = True
    pre_expiry_exit_seconds: float = 90.0  # Sell with this many seconds left
    pre_expiry_exit_min_pnl_cents: float = -0.03  # Only pre-expiry exit if PnL >= this per contract
    # Edge persistence: require N consecutive cycles with same-side edge before entry
    edge_confirmation_cycles: int = 2
    # Thesis-break exit: sell position when model flips against us
    thesis_break_enabled: bool = True
    thesis_break_threshold: float = 0.05  # model must cross 0.50 +/- this to trigger exit
    thesis_break_min_hold_seconds: float = 60.0  # minimum hold before thesis break can fire
    # Entry price filter: block cheap contracts with poor hit rates
    min_entry_price: float = 0.40
    # Per-asset min entry price override (e.g. ETH needs higher floor)
    asset_min_entry_price: dict[str, float] = {}
    # YES-side edge penalty: require more edge for YES (NO side is more profitable empirically)
    yes_side_edge_multiplier: float = 1.4
    # NO-side edge penalty: require more edge for NO
    no_side_edge_multiplier: float = 1.5
    # Per-asset edge multipliers: require more edge for noisier assets
    # Keys are asset symbols (e.g. "ETH"), values are multipliers applied to edge thresholds
    asset_edge_multipliers: dict[str, float] = {}
    # Per-asset stop-loss override: noisier assets may need wider stops
    asset_stop_loss_pct: dict[str, float] = {}
    # Per-strategy stop-loss: directional uses tighter SL (0 = use global)
    directional_stop_loss_pct: float = 0.0
    directional_stop_loss_max_dollar: float = 0.0
    # Disable directional trading for specific assets (keep MM only)
    asset_directional_disabled: list[str] = []
    # Zone filter: block expensive directional trades
    zone_filter_enabled: bool = True
    max_directional_price: float = 0.60
    zone_edge_multipliers: list[float] = [0.6, 0.8, 1.0]  # Zones 1, 2, 3
    # Expiry decay: require more edge as expiry approaches (model accuracy degrades)
    edge_expiry_decay_enabled: bool = True
    edge_expiry_decay_max: float = 1.8  # At 1 min left, require 1.8x normal edge
    # Phase timing: gate trades by window phase
    phase_filter_enabled: bool = True
    phase_observation_end: float = 420.0  # 7 min observation (early entries lose money)
    phase_confirmation_end: float = 540.0  # 9 min confirmation end
    phase_active_end: float = 720.0
    phase_late_end: float = 840.0
    phase_late_edge_multiplier: float = 1.3
    phase_late_confidence_boost: float = 0.05
    # Overreaction / bounce-back detection
    overreaction_enabled: bool = True
    overreaction_extreme_threshold: float = 0.20
    overreaction_momentum_reversal_threshold: float = 0.002
    # Cross-asset divergence: use other asset's implied prob as a lead signal
    cross_asset_divergence_enabled: bool = True
    # Path efficiency (PPE) filter: block fakeout entries with choppy price paths
    ppe_filter_enabled: bool = True
    ppe_min_threshold: float = 0.30  # Block directional if 300s PPE < this
    ppe_kelly_scaling_enabled: bool = True  # Scale Kelly fraction by PPE
    # Trend continuation extreme vol filter: block TC entries in extreme vol regime
    tc_extreme_vol_filter_enabled: bool = True
    # Composite quality score: require combined edge + confidence quality
    min_quality_score: float = 0.80
    # BTC beta leader: use BTC momentum to enable ETH directional
    btc_beta_enabled: bool = True
    btc_beta_min_signal: float = 0.40  # Min |btc_beta_signal| to override ETH directional disable
    # Quiet hours: skip directional trading during low-volume hours (MM still allowed)
    quiet_hours_enabled: bool = True
    quiet_hours_est: list[int] = [17, 18]  # Worst P&L hours (-$123): hard-block directional (EST)
    # Settlement-ride: enter late in window, hold to settlement (no TP/SL/pre-expiry)
    settlement_ride_enabled: bool = True
    settlement_ride_min_elapsed_seconds: float = 600.0  # Only enter after 10 min elapsed
    settlement_ride_min_edge: float = 0.03               # Lower edge ok (no exit fees)
    settlement_ride_min_implied_distance: float = 0.12   # Min |implied - 0.50| to enter
    settlement_ride_kelly_fraction: float = 0.10         # Conservative sizing (can't cut losses)
    # Per-asset settlement ride overrides: noisier assets need higher thresholds
    asset_settlement_ride_min_edge: dict[str, float] = {}
    asset_settlement_ride_min_implied_distance: dict[str, float] = {}
    # Disable market-making for specific assets
    asset_market_maker_disabled: list[str] = []
    # Per-asset minimum spread for market making
    asset_mm_min_spread: dict[str, float] = {}
    # Disable settlement ride for specific assets
    asset_settlement_ride_disabled: list[str] = []
    # Trend continuation: enter early when recent settlements show persistent trend
    trend_continuation_enabled: bool = True
    trend_continuation_min_streak: int = 3
    trend_continuation_max_phase: int = 2
    trend_continuation_min_implied_prob: float = 0.35
    trend_continuation_max_implied_prob: float = 0.65
    trend_continuation_streak_prob: float = 0.65
    trend_continuation_min_edge: float = 0.04
    trend_continuation_kelly_fraction: float = 0.15
    trend_continuation_momentum_threshold: float = 0.001  # Skip if momentum fights streak
    trend_continuation_min_entry_price: float = 0.30  # Relaxed vs global 0.40 (enters near 50/50)
    trend_continuation_extended_streak_threshold: int = 3  # Streak length requiring extra checks
    trend_continuation_min_confirming_signals: int = 3  # 3/4 technicals must confirm for 3+ streak
    trend_continuation_rsi_extreme_threshold: float = 70.0  # RSI overbought/oversold boundary
    # Certainty scalp: bet large on near-certain outcomes in last 3 min
    certainty_scalp_enabled: bool = True
    certainty_scalp_max_ttx: float = 240.0          # 4 min window (widened for vol-based path)
    certainty_scalp_min_ttx: float = 60.0            # At least 60s to get filled
    certainty_scalp_min_implied_prob: float = 0.85   # Market must show 85%+ one direction
    certainty_scalp_min_model_prob: float = 0.70     # Model must agree at 70%+ (legacy path)
    certainty_scalp_min_edge: float = 0.02           # Low bar (fees tiny at extremes)
    certainty_scalp_kelly_fraction: float = 0.30     # Aggressive sizing
    certainty_scalp_min_spot_distance_pct: float = 0.002  # 0.2% spot past strike
    certainty_scalp_min_fair_value_prob: float = 0.90  # Vol-based: require 90%+ mathematical prob
    # Per-strategy Kelly fraction for directional (0 = use global)
    directional_kelly_fraction: float = 0.0
    # Trend guard: block trades against majority momentum direction
    trend_guard_enabled: bool = False
    # MM vol filter: skip market-making in extreme volatility regime
    mm_vol_filter_enabled: bool = False
    # Volatility regime filter: block entries when realized vol is too high (coin-flip territory)
    vol_regime_filter_enabled: bool = True
    vol_regime_max_realized_vol: float = 0.008
    # Hold-to-settlement: skip TP/pre-expiry exit for profitable positions near expiry
    # Settling naturally avoids exit fees entirely ($0 vs maker/taker sell fee)
    hold_to_settle_seconds: float = 180.0  # Within this many seconds of expiry
    hold_to_settle_min_profit_cents: float = 0.15  # Min profit/contract to qualify


class RiskConfig(SettingsModel):
    max_position_per_market: int = 15
    # Never open or add to a position above this price, on either side (YES or
    # NO). Applies to every strategy. 0 = off.
    max_entry_price: float = 0.50
    # Skip predictions and new entries when the spot price is older than this
    # (frozen feed, for example after the computer slept). 0 = off.
    max_spot_age_seconds: float = 20.0
    max_total_exposure_dollars: float = 50.0
    max_daily_loss_dollars: float = 5.0
    max_concurrent_positions: int = 3
    kelly_fraction: float = 0.15
    min_balance_dollars: float = 50.0
    max_trades_per_day: int = 40
    cooldown_after_streak_minutes: int = 30
    max_consecutive_losses: int = 3
    # Drawdown circuit breaker: stop trading if daily P&L drops X below its peak
    drawdown_limit_enabled: bool = True
    drawdown_limit_dollars: float = 20.0  # Stop if daily PnL drops $20 from peak
    # Entry cooldown: minimum seconds between fills on the same market
    entry_cooldown_seconds: float = 30.0
    # Per-cycle contract cap: max contracts placed in a single strategy cycle
    max_contracts_per_cycle: int = 10
    # Fee-aware position sizing at extreme prices
    fee_extreme_price_threshold: float = 0.25
    fee_extreme_kelly_multiplier: float = 1.0
    # Zone-based Kelly scaling
    zone_kelly_multipliers: list[float] = [1.3, 1.15, 1.0, 0.7, 0.5]
    # Time-based position scaling: reduce size when less time for take-profit
    time_scale_enabled: bool = True
    time_scale_full_seconds: float = 480.0  # Full size above this time remaining
    time_scale_min_multiplier: float = 0.4  # Minimum scaling at expiry
    min_position_size: int = 5  # Don't enter with fewer than this many contracts
    # Directional high-price boost: size up directional at $0.50+
    directional_high_price_boost: float = 1.0  # Disabled: kelly_fraction controls sizing
    directional_high_price_threshold: float = 0.50
    # Per-asset position limits: noisier assets get smaller positions
    asset_max_position: dict[str, int] = {}
    asset_max_per_cycle: dict[str, int] = {}


class FeatureConfig(SettingsModel):
    momentum_windows: list[int] = [15, 60, 180, 600, 1800]
    volatility_window: int = 300


class DashboardConfig(SettingsModel):
    enabled: bool = True
    # The dashboard has no login. Keep it on this machine unless you put it
    # behind something that does; "0.0.0.0" exposes it to the whole network.
    host: str = "127.0.0.1"
    port: int = 8080
    # Allow the dashboard's paper -> live switch. Off by default so nothing
    # that can reach the dashboard can start real trading; use --mode live.
    allow_live_switch: bool = False


class LoggingConfig(SettingsModel):
    level: str = "INFO"
    file: str = "logs/bot.log"
    format: str = "json"


class DatabaseConfig(SettingsModel):
    path: str = "data/bot.db"
    # Seconds between market data ticks written per market (spot price, Kalshi
    # quotes, order book depth). History for research only; 0 turns it off.
    tick_log_interval_seconds: float = 10.0


class LearningConfig(SettingsModel):
    """Learning from recorded market settlements.

    The bot always records settlements when ``record_outcomes`` is on. Fit the
    weights and calibrator with ``scripts/learn_from_outcomes.py``; the bot
    uses them only when the matching flag below is on and the fit was accepted
    (it beat the current model on later, held-out markets).
    """

    record_outcomes: bool = True
    use_learned_weights: bool = False
    use_calibrator: bool = False
    weights_path: str = "data/learned_weights.json"
    calibrator_path: str = "data/calibrator.json"


class ScorecardConfig(SettingsModel):
    """Per-strategy scorecard: shrink or pause strategies that lose after fees.

    Scores come from the bot's own closed trades (net of fees) in the current
    mode over the last ``lookback_days``. Multipliers only ever reduce size.
    """

    enabled: bool = False
    lookback_days: int = 14
    min_trades: int = 30           # Closed trades needed before judging a strategy
    shrink_multiplier: float = 0.5  # Avg net P&L per trade <= 0
    pause_multiplier: float = 0.0   # Losing with ~95% confidence (0 = no new entries)
    refresh_seconds: float = 300.0


class PaperConfig(SettingsModel):
    """How paper mode simulates fills.

    With ``realistic_fills`` on, a resting (post_only) paper buy is not filled
    on submission. It fills only when the live Kalshi book shows a real seller
    at or below its price, for at most the size on offer, and is canceled like
    a live order if that never happens. With it off, every paper order fills
    instantly at its limit price (the old behaviour, which overstates P&L).
    """

    realistic_fills: bool = True


class FeeConfig(SettingsModel):
    """Kalshi fee schedule for the traded series.

    Fee = rate * contracts * price * (1 - price), rounded up to
    ``rounding_dollars``. KXBTC15M / KXETH15M charge takers 0.07 and makers
    nothing. Set ``maker_rate`` to 0.0175 only for series on Kalshi's
    maker-fee list, and ``rounding_dollars`` to 0.01 for broker accounts.
    """

    taker_rate: float = 0.07
    maker_rate: float = 0.0
    rounding_dollars: float = 0.0001


class BinanceFuturesConfig(SettingsModel):
    enabled: bool = True
    symbols: list[str] = ["BTCUSDT", "ETHUSDT"]
    funding_poll_interval: float = 45.0
    liquidation_ws_url: str = "wss://stream.bybit.com/v5/public/linear"
    funding_api_base: str = "https://api.bybit.com"


class BotSettings(SettingsModel):
    mode: Literal["paper", "live"] = "paper"
    kalshi: KalshiConfig = KalshiConfig()
    binance: BinanceConfig = BinanceConfig()
    secondary_feed: SecondaryFeedConfig = SecondaryFeedConfig()
    binance_futures: BinanceFuturesConfig = BinanceFuturesConfig()

    strategy: StrategyConfig = StrategyConfig()
    risk: RiskConfig = RiskConfig()
    features: FeatureConfig = FeatureConfig()
    logging: LoggingConfig = LoggingConfig()
    database: DatabaseConfig = DatabaseConfig()
    learning: LearningConfig = LearningConfig()
    scorecard: ScorecardConfig = ScorecardConfig()
    fees: FeeConfig = FeeConfig()
    paper: PaperConfig = PaperConfig()
    averaging: AveragingConfig = AveragingConfig()
    dashboard: DashboardConfig = DashboardConfig()

    @model_validator(mode="before")
    @classmethod
    def apply_env_overrides(cls, values: dict) -> dict:
        """Apply environment variable overrides for secrets."""
        if isinstance(values, dict):
            kalshi = values.get("kalshi", {})
            if isinstance(kalshi, dict):
                if not kalshi.get("api_key_id"):
                    kalshi["api_key_id"] = os.environ.get("KALSHI_API_KEY_ID", "")
                if not kalshi.get("private_key_path"):
                    kalshi["private_key_path"] = os.environ.get(
                        "KALSHI_PRIVATE_KEY_PATH", ""
                    )
                values["kalshi"] = kalshi

            # Backward compat: auto-populate assets from legacy binance/secondary_feed
            kalshi = values.get("kalshi", {})
            if isinstance(kalshi, dict) and not kalshi.get("assets"):
                binance = values.get("binance", {})
                secondary = values.get("secondary_feed", {})
                series = kalshi.get("series_ticker", "KXBTC15M")
                kalshi["assets"] = [
                    {
                        "series_ticker": series,
                        "symbol": "BTC",
                        "primary_ws_url": binance.get("ws_url", "wss://ws-feed.exchange.coinbase.com") if isinstance(binance, dict) else "wss://ws-feed.exchange.coinbase.com",
                        "primary_symbol": binance.get("symbol", "BTC-USD") if isinstance(binance, dict) else "BTC-USD",
                        "secondary_ws_url": secondary.get("ws_url", "") if isinstance(secondary, dict) else "",
                        "secondary_symbol": secondary.get("symbol", "") if isinstance(secondary, dict) else "",
                    }
                ]
                values["kalshi"] = kalshi
        return values


def load_settings(config_path: str = "config/settings.yaml") -> BotSettings:
    """Load settings from YAML file with environment variable overrides."""
    path = Path(config_path)
    if not path.exists():
        # Falling back to built-in defaults would trade with limits nobody chose
        raise FileNotFoundError(f"Settings file not found: {path.resolve()}")
    with open(path) as f:
        data = yaml.safe_load(f) or {}
    return BotSettings(**data)
