"""Main bot orchestrator: wires all components and runs the async event loop."""

from __future__ import annotations

import argparse
import asyncio
import math
import signal
import time
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import structlog

from src.config import BinanceConfig, BotSettings, StrategyConfig, load_settings
from src.data.binance_feed import BinanceFeed
from src.data.binance_futures_feed import BinanceFuturesFeed
from src.data.chainlink_feed import ChainlinkFeed
from src.data.time_profile import TimeProfiler
from src.data.coinbase_hour import last_hour
from src.data.data_hub import DataHub
from src.data.database import Database
from src.data.kalshi_auth import KalshiAuth, NoKey
from src.data.kalshi_client import KalshiRestClient
from src.data.kalshi_ws import KalshiWebSocket
from src.data.market_scanner import MarketScanner
from src.data.models import CompletedTrade, MarketSnapshot, Position, TradeSignal
from src.execution.order_manager import OrderManager, OrderState
from src.execution.position_tracker import PositionState, PositionTracker
from src.features.feature_engine import FeatureEngine
from src.data.outcomes import parse_market_outcome
from src.model.learning import CalibrationMap, load_calibration_map, load_learned_weights
from src.model.predict import HeuristicModel, ProbabilityModel
from src.risk.position_sizer import PositionSizer
from src.risk.risk_manager import RiskManager
from src.risk.strategy_scorecard import StrategyScorecard
from src.risk.volatility import VolatilityTracker
from src.dashboard.server import DashboardServer, DashboardState
from src.strategy.averager import Averager
from src.strategy.edge_detector import EdgeDetector
from src.strategy.signal_combiner import SignalCombiner
from src.strategy.value_hold import TAG, ValueHold
from src.strategy.wiki_blocklist import WikiBlocklist, load_wiki_blocklist

logger = structlog.get_logger()

PAPER_SETTINGS = "config/settings.yaml"
LIVE_SETTINGS = "config/settings.live.yaml"


class TradingBot:
    """Main bot orchestrator.

    Initializes all components and runs concurrent asyncio tasks:
    1. strategy_loop — core trading logic every N seconds
    2. market_scan_loop — discover new markets every 60s
    3. position_monitor_loop — check exits every 10s
    4. health_check_loop — log bot status every 60s
    """

    def __init__(self, settings: BotSettings):
        self._settings = settings
        self._running = False
        self._shutdown_started = False
        self._cycle_count = 0
        self._start_time: datetime | None = None

        # Balance cache (avoid API call every 4s cycle)
        self._cached_balance: Decimal | None = None
        self._balance_fetched_at: float = 0.0  # monotonic time
        self._balance_cache_ttl: float = 10.0  # seconds

        # Prediction cache for thesis-break checks in monitor loop
        self._last_predictions: dict[str, object] = {}  # ticker → PredictionResult

        # Thesis-break cooldown: don't re-enter markets after getting stopped out
        # ticker → strategy_tag that caused the exit
        self._thesis_break_markets: dict[str, str] = {}

        # Take-profit cooldown: block re-entry after TP for rest of window
        # ticker → (exit_time, strategy_tag)
        self._take_profit_markets: dict[str, tuple[datetime, str]] = {}

        # Stop-loss cooldown: block directional re-entry after SL on same market
        # ticker → set (one shot per market — if thesis was wrong, don't retry)
        self._stop_loss_markets: set[str] = set()

        # Fee tracking for dashboard
        self._total_fees: Decimal = Decimal("0")

        # Background settlement polling tasks (non-blocking)
        self._pending_settlements: dict[str, asyncio.Task] = {}

        # Data layer
        if settings.kalshi.public_data_only and settings.mode == "live":
            raise ValueError("Live mode needs a Kalshi key: turn kalshi.public_data_only off")
        self._auth = NoKey() if settings.kalshi.public_data_only else KalshiAuth(
            settings.kalshi.api_key_id,
            settings.kalshi.private_key_path,
        )
        self._kalshi_rest = KalshiRestClient(settings.kalshi, self._auth)
        self._kalshi_ws = KalshiWebSocket(settings.kalshi, self._auth)

        # Per-asset price feeds and scanners
        self._feeds: dict[str, BinanceFeed] = {}
        self._secondary_feeds: dict[str, BinanceFeed] = {}
        self._chainlink_feeds: dict[str, ChainlinkFeed] = {}
        self._scanners: dict[str, MarketScanner] = {}

        for asset in settings.kalshi.assets:
            # Primary price feed
            self._feeds[asset.symbol] = BinanceFeed(
                BinanceConfig(ws_url=asset.primary_ws_url, symbol=asset.primary_symbol)
            )
            # Secondary price feed (optional)
            if asset.secondary_ws_url:
                self._secondary_feeds[asset.symbol] = BinanceFeed(
                    BinanceConfig(ws_url=asset.secondary_ws_url, symbol=asset.secondary_symbol)
                )
            # Chainlink oracle feed (optional)
            if asset.chainlink_contract:
                self._chainlink_feeds[asset.symbol] = ChainlinkFeed(
                    symbol=asset.symbol,
                    contract_address=asset.chainlink_contract,
                    rpc_url=asset.chainlink_rpc_url or None,
                )
            # Market scanner with per-asset series_ticker
            scanner_config = settings.kalshi.model_copy(update={"series_ticker": asset.series_ticker})
            self._scanners[asset.symbol] = MarketScanner(self._kalshi_rest, scanner_config)

        # Binance Futures feed (funding rate + liquidations)
        self._futures_feed: BinanceFuturesFeed | None = None
        if settings.binance_futures.enabled:
            fc = settings.binance_futures
            self._futures_feed = BinanceFuturesFeed(
                symbols=fc.symbols,
                funding_poll_interval=fc.funding_poll_interval,
                liquidation_ws_url=fc.liquidation_ws_url,
                funding_api_base=fc.funding_api_base,
            )

        self._data_hub = DataHub(
            self._kalshi_rest,
            self._kalshi_ws,
            feeds=self._feeds,
            scanners=self._scanners,
            secondary_feeds=self._secondary_feeds,
            chainlink_feeds=self._chainlink_feeds,
            futures_feed=self._futures_feed,
            strategy_config=settings.strategy,
            asset_configs=settings.kalshi.assets,
            max_spot_age_seconds=settings.risk.max_spot_age_seconds,
        )
        self._db = Database(settings.database.path)

        # Dashboard (must be before feature engine which references settlement_history)
        self._dashboard_state = DashboardState()
        self._dashboard_state.mode = settings.mode
        if settings.strategy.quiet_hours_enabled:
            self._dashboard_state.quiet_hours_est = settings.strategy.quiet_hours_est
        self._dashboard_state.strategy_toggles = {
            "directional": settings.strategy.directional_enabled,
            "fomo": settings.strategy.fomo_enabled,
            "certainty_scalp": settings.strategy.certainty_scalp_enabled,
            "settlement_ride": settings.strategy.settlement_ride_enabled,
            "trend_continuation": settings.strategy.trend_continuation_enabled,
            "market_making": settings.strategy.use_market_maker,
            "phase_filter": settings.strategy.phase_filter_enabled,
            "trend_guard": settings.strategy.trend_guard_enabled,
            "mm_vol_filter": settings.strategy.mm_vol_filter_enabled,
            "ppe_filter": settings.strategy.ppe_filter_enabled,
            "tc_extreme_vol_filter": settings.strategy.tc_extreme_vol_filter_enabled,
        }
        # Snapshot startup config for dashboard Settings tab
        self._dashboard_state.startup_config = {
            "mode": settings.mode,
            "strategy": settings.strategy.model_dump(),
            "risk": settings.risk.model_dump(),
            "features": settings.features.model_dump(),
            "averaging": settings.averaging.model_dump(),
        }
        # Load live config for comparison in Settings tab
        live_path = Path("config/settings.live.yaml")
        if live_path.exists():
            live_settings = load_settings(str(live_path))
            self._dashboard_state.live_config = {
                "mode": live_settings.mode,
                "strategy": live_settings.strategy.model_dump(),
                "risk": live_settings.risk.model_dump(),
                "features": live_settings.features.model_dump(),
                "averaging": live_settings.averaging.model_dump(),
            }
        self._dashboard_server = DashboardServer(
            self._dashboard_state,
            settings.dashboard.host,
            settings.dashboard.port,
            db=self._db,
            bot=self,
            allow_live_switch=settings.dashboard.allow_live_switch,
        ) if settings.dashboard.enabled else None

        # Feature engine (pass shared settlement_history dict reference)
        self._feature_engine = FeatureEngine(
            settings.features,
            settlement_history=self._dashboard_state.settlement_history,
        )

        # Model
        self._model: ProbabilityModel = HeuristicModel()
        self._calibration_map: CalibrationMap | None = None
        self._outcome_skip: set[str] = set()  # tickers whose outcome lookup failed this session
        self._load_learned_model_state()

        # Last time a research tick was written, per market
        self._last_stale_warning: float = 0.0
        self._last_tick_logged: dict[str, datetime] = {}

        # Fee schedule (single source of truth lives on EdgeDetector)
        EdgeDetector.configure_fees(
            settings.fees.taker_rate, settings.fees.maker_rate, settings.fees.rounding_dollars
        )

        # Risk
        self._position_sizer = PositionSizer(settings.risk, strategy_config=settings.strategy)
        self._strategy_scorecard = StrategyScorecard(settings.scorecard)
        self._risk_manager = RiskManager(settings.risk)
        # One per asset: BTC must not be judged by ETH's volatility
        self._vol_trackers = {a.symbol: VolatilityTracker() for a in settings.kalshi.assets}

        # Time profiler (optional, controlled by config)
        self._time_profiler: TimeProfiler | None = None
        if settings.strategy.use_time_profiles:
            self._time_profiler = TimeProfiler(
                lookback_days=settings.strategy.time_profile_lookback_days
            )

        # Strategy (needs vol_trackers, so must come after risk)
        self._signal_combiners = self._build_signal_combiners(settings.strategy)

        # Strategy two replaces all of the above when its profile is chosen
        self._value_hold: ValueHold | None = None
        if settings.strategy.profile == "value_hold":
            if settings.mode == "live":
                raise ValueError("strategy.profile value_hold runs in paper mode only")
            self._value_hold = ValueHold(
                settings.strategy,
                settings.risk.max_entry_price,
                settled=lambda: self._dashboard_state.settlement_history.get("BTC", []),
            )
            self._feeds["BTC"].on_price(self._value_hold.prices.add)
            self._dashboard_state.strategy_toggles = {TAG: True}  # none of the others runs
            # Without a key the books come over REST: never reuse one from the cycle before
            self._data_hub.REST_BOOK_TTL_SECONDS = 1.0

        # Failed-strategy blocklist (frozen wiki snapshot). Off unless the flag is set.
        self._wiki_blocklist: WikiBlocklist | None = None
        if settings.strategy.wiki_blocklist_enabled:
            snapshot_path = Path(settings.strategy.wiki_blocklist_snapshot)
            if not snapshot_path.is_absolute():
                snapshot_path = Path(__file__).resolve().parent.parent / snapshot_path
            self._wiki_blocklist = load_wiki_blocklist(snapshot_path)
            logger.info(
                "wiki_blocklist_loaded",
                snapshot=self._wiki_blocklist.snapshot_id,
                blocked=sorted(self._wiki_blocklist.blocked),
            )

        # Averaging
        self._averager: Averager | None = None
        if settings.averaging.enabled:
            self._averager = Averager(settings.averaging)

        # Execution
        self._order_manager = OrderManager(self._kalshi_rest, settings)
        self._position_tracker = PositionTracker(
            self._kalshi_rest, self._db, paper_mode=(settings.mode == "paper")
        )

    def _build_signal_combiners(self, strategy: StrategyConfig) -> dict[str, SignalCombiner]:
        """One signal combiner per asset, each with that asset's volatility."""
        return {
            symbol: SignalCombiner(
                strategy,
                vol_tracker=tracker,
                time_profiler=self._time_profiler,
                settlement_history=self._dashboard_state.settlement_history,
            )
            for symbol, tracker in self._vol_trackers.items()
        }

    def _combiner_for(self, ticker: str) -> SignalCombiner:
        return self._signal_combiners[self._data_hub._ticker_to_symbol(ticker)]

    def _load_learned_model_state(self) -> None:
        """Apply learned weights / calibrator when enabled and accepted."""
        cfg = self._settings.learning
        weights_loaded = False
        if cfg.use_learned_weights and isinstance(self._model, HeuristicModel):
            try:
                weights = load_learned_weights(cfg.weights_path)
            except Exception:
                logger.exception("learned_weights_load_failed", path=cfg.weights_path)
                weights = None
            if weights:
                self._model.set_base_weights(weights)
                weights_loaded = True
                logger.info("learned_weights_loaded", path=cfg.weights_path, weights=weights)
            else:
                logger.warning("learned_weights_unavailable", path=cfg.weights_path)
        if cfg.use_calibrator:
            try:
                cal = load_calibration_map(cfg.calibrator_path)
            except Exception:
                logger.exception("calibrator_load_failed", path=cfg.calibrator_path)
                cal = None
            if cal is None:
                logger.warning("calibrator_unavailable", path=cfg.calibrator_path)
            elif cal.fitted_on == "learned_weights" and not weights_loaded:
                # A map fitted to the learned model's outputs would mis-correct the defaults
                logger.warning("calibrator_skipped_weights_mismatch", fitted_on=cal.fitted_on)
            else:
                self._calibration_map = cal
                logger.info("calibrator_loaded", path=cfg.calibrator_path, fitted_on=cal.fitted_on)

    def _apply_calibration(self, prediction):
        """Map the model's probability through the fitted calibrator, if any.

        The uncalibrated value is kept in features_used so logged predictions
        can be used to refit the calibrator later.
        """
        if self._calibration_map is None:
            return prediction
        raw = prediction.probability_yes
        calibrated = round(self._calibration_map.apply(raw), 4)
        features_used = dict(prediction.features_used)
        features_used["uncalibrated_probability"] = raw
        return prediction.model_copy(
            update={"probability_yes": calibrated, "features_used": features_used}
        )

    async def _record_outcomes(self, settled_by_asset: dict[str, list[dict]]) -> int:
        """Store settlements in the outcomes table so predictions can be scored.

        Records every settled market in the recent lists, then backfills
        markets the bot predicted on that still have no outcome (for example
        from before outcome recording existed, or while the bot was down).
        """
        recorded = 0
        candidates: dict[str, dict] = {}
        for settled in settled_by_asset.values():
            for m in settled:
                parsed = parse_market_outcome(m)
                if parsed is not None:
                    candidates[parsed["market_ticker"]] = parsed
        if candidates:
            existing = await self._db.get_recorded_outcome_tickers(list(candidates))
            for ticker, parsed in candidates.items():
                if ticker in existing:
                    continue
                await self._db.insert_outcome(
                    market_ticker=ticker,
                    btc_open=parsed["btc_open"],
                    btc_close=parsed["btc_close"],
                    result=parsed["result"],
                    settlement_time=parsed["settlement_time"],
                )
                recorded += 1

        missing = await self._db.get_predicted_tickers_missing_outcome(
            limit=20 + len(self._outcome_skip)
        )
        for ticker in [t for t in missing if t not in self._outcome_skip][:20]:
            try:
                raw = await self._kalshi_rest.get_market_raw(ticker)
            except Exception:
                self._outcome_skip.add(ticker)
                continue
            parsed = parse_market_outcome(raw)
            if parsed is None:
                self._outcome_skip.add(ticker)
                continue
            await self._db.insert_outcome(
                market_ticker=ticker,
                btc_open=parsed["btc_open"],
                btc_close=parsed["btc_close"],
                result=parsed["result"],
                settlement_time=parsed["settlement_time"],
            )
            recorded += 1

        if recorded:
            await self._db.flush()
            logger.info("outcomes_recorded", count=recorded)
        return recorded

    async def start(self) -> None:
        """Main entry point: run until a shutdown signal, then always clean up."""
        try:
            await self._run()
        except asyncio.CancelledError:
            pass
        finally:
            await self.shutdown()

    async def _run(self) -> None:
        """Connect, subscribe, and run concurrent loops."""
        self._running = True
        self._start_time = datetime.now(timezone.utc)

        asset_symbols = [a.symbol for a in self._settings.kalshi.assets]
        logger.info(
            "bot_starting",
            mode=self._settings.mode,
            assets=asset_symbols,
        )

        # Setup signal handlers
        self._setup_signal_handlers()

        # Initialize database
        await self._db.connect()

        # Start dashboard
        self._dashboard_state.start_time = self._start_time
        if self._dashboard_server:
            await self._dashboard_server.start()

        await self._restore_risk_state(self._risk_manager, self._settings.mode)
        if self._value_hold is not None:
            # It holds every buy to the end, so a restart often falls inside one
            for buy in await self._db.get_open_buys(self._settings.mode, TAG):
                self._position_tracker.restore({**buy, "strategy_tag": TAG})
                logger.info("open_buy_restored", ticker=buy["ticker"], count=buy["count"])

        # Connect data sources
        await self._data_hub.start()

        # Fetch time profiles (once per asset)
        if self._time_profiler is not None:
            for asset in self._settings.kalshi.assets:
                binance_symbol = asset.symbol + "USDT"  # e.g. "BTCUSDT", "ETHUSDT"
                await self._time_profiler.fetch_hourly_klines(binance_symbol)

        # Initial market scan — all scanners
        total_active = 0
        for scanner in self._scanners.values():
            await scanner.scan()
            for ticker in scanner.active_markets:
                await self._data_hub.subscribe_market(ticker)
            total_active += len(scanner.active_markets)

        # Initial settlement history fetch so the feature is available from cycle 1
        try:
            for asset in self._settings.kalshi.assets:
                settled = await self._kalshi_rest.get_settled_markets(
                    asset.series_ticker, limit=5
                )
                self._dashboard_state.settlement_history[asset.symbol] = settled
            logger.info("initial_settlement_history_loaded")
        except Exception:
            logger.warning("initial_settlement_history_failed")

        # Hydrate resting orders from exchange (recover state after restart)
        try:
            hydrated = await self._order_manager.hydrate_from_exchange()
            if hydrated:
                logger.info("orders_hydrated_on_startup", count=hydrated)
        except Exception:
            logger.warning("order_hydration_failed")

        # Fetch initial balance so it appears on dashboard immediately
        try:
            initial_balance = await self._get_balance(force=True)
            self._push_risk_to_dashboard(float(initial_balance))
            logger.info("initial_balance_fetched", balance=float(initial_balance))
        except Exception:
            logger.warning("initial_balance_fetch_failed")

        logger.info(
            "bot_started",
            active_markets=total_active,
            assets=asset_symbols,
        )

        # Run concurrent tasks
        tasks = [
            asyncio.create_task(self._strategy_loop(), name="strategy"),
            asyncio.create_task(self._market_scan_loop(), name="market_scan"),
            asyncio.create_task(self._position_monitor_loop(), name="position_monitor"),
            asyncio.create_task(self._health_check_loop(), name="health_check"),
        ]
        if self._time_profiler is not None:
            tasks.append(
                asyncio.create_task(
                    self._time_profile_refresh_loop(), name="time_profile_refresh"
                )
            )

        if self._value_hold is not None:
            tasks.append(asyncio.create_task(self._last_hour_loop(), name="last_hour"))

        # Wait until shutdown signal
        await asyncio.gather(*tasks)

    async def _restore_risk_state(self, risk_manager: RiskManager, mode: str) -> None:
        """Load today's P&L and trade count so a restart keeps the daily limits."""
        midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        try:
            # A losing streak runs on past midnight, so look one day further back
            closed, _ = await self._db.get_results_since(midnight - timedelta(days=1), mode)
            _, entries = await self._db.get_results_since(midnight, mode)
            risk_manager.restore_today(closed, entries, day_start=midnight)
        except Exception:
            logger.exception("risk_state_restore_failed")

    def _spot_is_stale(self, snapshot: MarketSnapshot) -> bool:
        """True when the spot price is too old to predict or trade on."""
        limit = self._settings.risk.max_spot_age_seconds
        age = snapshot.spot_age_seconds
        if limit <= 0 or age is None or age <= limit:
            return False
        now = time.time()
        if now - self._last_stale_warning >= 60:
            self._last_stale_warning = now
            logger.warning(
                "spot_price_stale_skipping",
                ticker=snapshot.market_ticker,
                spot_age_seconds=round(age, 1),
                limit_seconds=limit,
            )
        return True

    async def _log_tick(self, snapshot: MarketSnapshot) -> None:
        """Write a throttled market data tick (spot, quotes, book depth) for research.

        Never raises: a logging failure must not interrupt trading.
        """
        interval = self._settings.database.tick_log_interval_seconds
        if interval <= 0:
            return
        ticker = snapshot.market_ticker
        now = snapshot.timestamp
        last = self._last_tick_logged.get(ticker)
        if last is not None and (now - last).total_seconds() < interval:
            return
        try:
            ob = snapshot.orderbook
            await self._db.insert_tick(
                timestamp=now,
                btc_price=float(snapshot.spot_price),
                kalshi_yes_bid=float(ob.best_yes_bid) if ob.best_yes_bid is not None else None,
                kalshi_yes_ask=float(ob.best_yes_ask) if ob.best_yes_ask is not None else None,
                kalshi_spread=float(snapshot.spread) if snapshot.spread is not None else None,
                market_ticker=ticker,
                asset=FeatureEngine._extract_asset_symbol(ticker.upper()),
                kalshi_no_bid=float(ob.best_no_bid) if ob.best_no_bid is not None else None,
                yes_bid_depth=ob.yes_bid_depth,
                no_bid_depth=ob.no_bid_depth,
                yes_top_qty=ob.yes_levels[0].quantity if ob.yes_levels else None,
                no_top_qty=ob.no_levels[0].quantity if ob.no_levels else None,
                time_to_expiry=snapshot.time_to_expiry_seconds,
                secondary_price=(
                    float(snapshot.secondary_spot_price)
                    if snapshot.secondary_spot_price is not None
                    else None
                ),
                spot_source=snapshot.spot_source,
            )
            self._last_tick_logged[ticker] = now
            if len(self._last_tick_logged) > 200:
                # Drop markets that expired long ago
                cutoff = now - timedelta(hours=1)
                self._last_tick_logged = {
                    t: ts for t, ts in self._last_tick_logged.items() if ts >= cutoff
                }
        except Exception:
            logger.warning("tick_log_failed", ticker=ticker, exc_info=True)

    async def _strategy_loop(self) -> None:
        """Core trading loop — runs every poll_interval_seconds."""
        interval = self._settings.strategy.poll_interval_seconds

        # Wait for initial data
        await asyncio.sleep(2)

        while self._running:
            try:
                await self._run_one_cycle()
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("strategy_cycle_error")
                await asyncio.sleep(10)  # Back off on unexpected errors
            else:
                await asyncio.sleep(interval)

    async def _run_one_cycle(self) -> None:
        """Execute one strategy cycle across all assets."""
        self._cycle_count += 1
        ds = self._dashboard_state
        ds.cycle = self._cycle_count

        # Paused from the dashboard: pull waiting orders, open nothing new, but keep
        # recording prices and predictions (see _entries_off)
        if self._dashboard_state.trading_paused:
            await self._order_manager.cancel_all()

        # Collect current market from each scanner
        markets_to_process = []
        for scanner in self._scanners.values():
            m = scanner.get_current_market()
            if m:
                markets_to_process.append(m)

        if not markets_to_process:
            ds.add_decision(self._cycle_count, "no_market", "No active market")
            return

        # Sync quiet hours override from dashboard to the signal combiners
        for combiner in self._signal_combiners.values():
            combiner.quiet_hours_override = self._dashboard_state.quiet_hours_override

        # Sync strategy toggles from dashboard to config
        st = self._dashboard_state.strategy_toggles
        self._settings.strategy.directional_enabled = st.get("directional", True)
        self._settings.strategy.fomo_enabled = st.get("fomo", False)
        self._settings.strategy.certainty_scalp_enabled = st.get("certainty_scalp", True)
        self._settings.strategy.settlement_ride_enabled = st.get("settlement_ride", True)
        self._settings.strategy.use_market_maker = st.get("market_making", True)
        self._settings.strategy.trend_continuation_enabled = st.get("trend_continuation", True)
        self._settings.strategy.phase_filter_enabled = st.get("phase_filter", True)
        self._settings.strategy.trend_guard_enabled = st.get("trend_guard", False)
        self._settings.strategy.mm_vol_filter_enabled = st.get("mm_vol_filter", False)
        self._settings.strategy.ppe_filter_enabled = st.get("ppe_filter", True)
        self._settings.strategy.tc_extreme_vol_filter_enabled = st.get(
            "tc_extreme_vol_filter", True
        )

        await asyncio.gather(*(self._process_market(m) for m in markets_to_process))
        await self._db.flush()

    def _entries_off(self, asset_symbol: str) -> str | None:
        """Why new entries are switched off from the dashboard, or None."""
        ds = self._dashboard_state
        if ds.trading_paused:
            return "Trading paused from dashboard"
        if (asset_symbol == "BTC" and ds.btc_disabled) or (
            asset_symbol == "ETH" and ds.eth_disabled
        ):
            return f"{asset_symbol} switched off from dashboard"
        if self._value_hold is not None and not ds.strategy_toggles.get(TAG, True):
            return "Strategy two switched off from dashboard"
        return None

    async def _process_market(self, market) -> None:
        """Process a single market within a strategy cycle."""
        ds = self._dashboard_state
        ticker = market.ticker
        # Resolve asset symbol for per-asset dashboard state
        asset_symbol = self._data_hub._ticker_to_symbol(ticker)

        entries_off = self._entries_off(asset_symbol)
        if entries_off:
            await self._order_manager.cancel_market_orders(ticker)
        close_time = market.close_time or market.expected_expiration_time or market.expiration_time
        # Use local variables to avoid race conditions with asyncio.gather
        local_market = {
            "ticker": ticker,
            "event_ticker": market.event_ticker,
            "title": market.title,
            "yes_sub_title": market.yes_sub_title,
            "expiry": str(market.expiration_time) if market.expiration_time else None,
            "close_time": close_time.isoformat() if close_time else None,
            "volume": market.volume,
        }
        ds.market = local_market

        # Build snapshot
        snapshot = await self._data_hub.get_snapshot(ticker)
        if snapshot is None:
            ds.add_decision(self._cycle_count, "no_market", f"No snapshot for {ticker}")
            return

        if self._spot_is_stale(snapshot):
            # Orders still waiting were priced on the old spot price
            await self._order_manager.cancel_market_orders(ticker)
            ds.add_decision(
                self._cycle_count, "reject",
                f"Spot price stale ({snapshot.spot_age_seconds:.0f}s old): no prediction",
            )
            return

        await self._log_tick(snapshot)

        ob = snapshot.orderbook
        try:
            local_snapshot = {
                "spot_price": float(snapshot.spot_price),
                "implied_prob": float(snapshot.implied_yes_prob) if snapshot.implied_yes_prob else None,
                "time_to_expiry": snapshot.time_to_expiry_seconds,
                "strike_price": float(snapshot.strike_price) if snapshot.strike_price else None,
                "statistical_fair_value": snapshot.statistical_fair_value,
                "secondary_spot_price": (
                    float(snapshot.secondary_spot_price) if snapshot.secondary_spot_price else None
                ),
                "cross_exchange_spread": snapshot.cross_exchange_spread,
                "cross_exchange_lead": snapshot.cross_exchange_lead,
                "taker_buy_volume": snapshot.taker_buy_volume,
                "taker_sell_volume": snapshot.taker_sell_volume,
                "chainlink_oracle_price": float(snapshot.chainlink_oracle_price) if snapshot.chainlink_oracle_price else None,
                "chainlink_divergence": snapshot.chainlink_divergence,
                "chainlink_round_updated": snapshot.chainlink_round_updated,
                "time_elapsed": snapshot.time_elapsed_seconds,
                "window_phase": snapshot.window_phase,
                "orderbook": {
                    "best_yes_bid": str(ob.best_yes_bid) if ob.best_yes_bid else None,
                    "best_no_bid": str(ob.best_no_bid) if ob.best_no_bid else None,
                    "spread": str(ob.spread) if ob.spread else None,
                    "yes_depth": ob.yes_bid_depth,
                    "no_depth": ob.no_bid_depth,
                    "implied_prob": float(ob.implied_yes_prob) if ob.implied_yes_prob else None,
                },
            }
        except Exception:
            logger.warning("snapshot_dict_failed", ticker=ticker)
            local_snapshot = {}
        ds.snapshot = local_snapshot

        # Compute features
        features = self._feature_engine.compute(snapshot)

        # Cross-asset implied probability divergence
        if self._settings.strategy.cross_asset_divergence_enabled:
            other_prob = self._get_other_asset_implied_prob(asset_symbol)
            if other_prob is not None and snapshot.implied_yes_prob is not None:
                this_implied = float(snapshot.implied_yes_prob)
                raw_divergence = other_prob - this_implied
                features.cross_asset_divergence = math.tanh(raw_divergence / 0.15)

        local_features = {
            name: getattr(features, name, 0.0) or 0.0
            for name in features.feature_names()
        }
        ds.features = local_features

        # Update this asset's volatility tracker
        vol_tracker = self._vol_trackers[asset_symbol]
        combiner = self._signal_combiners[asset_symbol]
        vol_tracker.update(features.realized_vol_5min)

        # Dampen Chainlink in high vol (stale oracle creates false signals)
        chainlink_mult = {"low": 1.0, "normal": 1.0, "high": 0.5, "extreme": 0.25}.get(
            vol_tracker.current_regime, 1.0
        )
        multipliers: dict[str, float] = {}
        if self._time_profiler is not None and self._time_profiler.loaded:
            session = self._time_profiler.get_current_session()
            multipliers = dict(self._time_profiler.get_weight_multipliers(session))
        multipliers["chainlink"] = multipliers.get("chainlink", 1.0) * chainlink_mult
        # Set every cycle, so the damping also ends when volatility calms down
        self._model.set_weight_multipliers(multipliers)

        # Get model prediction
        prediction = self._apply_calibration(
            self._model.predict(features, market_ticker=ticker)
        )

        local_prediction = {
            "probability": prediction.probability_yes,
            "confidence": prediction.confidence,
            "model": prediction.model_name,
            "signals": {
                "momentum": prediction.features_used.get("mom_signal", 0),
                "technical": prediction.features_used.get("tech_signal", 0),
                "flow": prediction.features_used.get("flow_signal", 0),
                "mean_reversion": prediction.features_used.get("mr_signal", 0),
                "cross_exchange": prediction.features_used.get("cross_exchange_signal", 0),
                "taker_flow": prediction.features_used.get("taker_signal", 0),
                "settlement": prediction.features_used.get("settlement_signal", 0),
                "cross_asset": prediction.features_used.get("cross_asset_signal", 0),
                "chainlink": prediction.features_used.get("chainlink_signal", 0),
                "btc_beta": prediction.features_used.get("btc_beta_signal", 0),
                "funding_rate": prediction.features_used.get("funding_signal", 0),
                "liquidation": prediction.features_used.get("liquidation_signal", 0),
                "time_decay": prediction.features_used.get("time_decay_signal", 0),
            },
        }
        ds.prediction = local_prediction

        # Cache prediction for thesis-break checks
        self._last_predictions[ticker] = prediction

        # Log prediction for data collection
        try:
            if snapshot.implied_yes_prob is None:
                # Skip the row: a made-up 50% price would corrupt later analysis
                logger.warning("prediction_not_saved_no_market_price", ticker=ticker)
            else:
                implied = float(snapshot.implied_yes_prob)
                await self._db.insert_prediction(
                    market_ticker=ticker,
                    prediction=prediction,
                    implied_prob=implied,
                    edge=abs(prediction.probability_yes - implied),
                )
        except Exception:
            logger.warning("prediction_save_failed", ticker=ticker, exc_info=True)

        # Get current position for this market
        current_position = self._position_tracker.get_market_position_count(ticker)

        # Generate signals
        if entries_off:
            signals = []
            if self._value_hold is not None and asset_symbol == "BTC":
                self._value_hold.see(snapshot)  # its forecast needs the quotes later on
        elif self._value_hold is not None:
            signals = await self._value_hold_signals(asset_symbol, snapshot, combiner)
        else:
            signals = combiner.evaluate(prediction, snapshot, current_position, features=features)

        # Failed-strategy blocklist: drop entries from blocked strategies, log the snapshot used
        if self._wiki_blocklist is not None and signals:
            signals, wiki_dropped = self._wiki_blocklist.split(signals)
            logger.info(
                "wiki_blocklist_checked",
                ticker=ticker,
                snapshot=self._wiki_blocklist.snapshot_id,
                blocked_types=[s.signal_type for s in wiki_dropped],
            )

        # Update edge analysis from the internal edge detector
        edge_analysis = (self._value_hold or combiner._edge_detector).last_analysis
        if edge_analysis:
            ds.edge = edge_analysis

        # Update FOMO analysis from the internal FOMO detector
        if combiner._fomo_detector is not None:
            fomo_analysis = combiner._fomo_detector.last_analysis
            if fomo_analysis:
                ds.fomo = fomo_analysis

        # Write per-asset dashboard state for tabbed UI
        # Use local variables to avoid cross-market contamination from asyncio.gather
        ds.per_asset[asset_symbol] = {
            "market": local_market,
            "snapshot": local_snapshot,
            "features": dict(local_features),
            "prediction": dict(local_prediction),
            "edge": dict(ds.edge) if ds.edge else {},
            "fomo": dict(ds.fomo) if ds.fomo else {},
        }

        if entries_off:
            ds.add_decision(self._cycle_count, "reject", entries_off)
            return

        # Take-profit cooldown: block all re-entry after TP (except MM, certainty scalp, trend cont)
        tp_cooldown = self._settings.strategy.take_profit_cooldown_seconds
        if ticker in self._take_profit_markets and tp_cooldown > 0:
            tp_exit_time, tp_strategy = self._take_profit_markets[ticker]
            elapsed = (datetime.now(timezone.utc) - tp_exit_time).total_seconds()
            if elapsed < tp_cooldown:
                exempt = ("market_making", "certainty_scalp", "trend_continuation")
                buy_signals = [s for s in signals if s.action == "buy" and s.signal_type not in exempt]
                if buy_signals:
                    logger.info(
                        "take_profit_cooldown_blocked",
                        ticker=ticker,
                        elapsed=round(elapsed, 1),
                        cooldown=tp_cooldown,
                        blocked_count=len(buy_signals),
                        blocked_types=[s.signal_type for s in buy_signals],
                    )
                    signals = [s for s in signals if s.action != "buy" or s.signal_type in exempt]
            else:
                # Cooldown expired, remove from tracking
                del self._take_profit_markets[ticker]

        # Stop-loss cooldown: block directional re-entry after SL (one shot per market)
        if ticker in self._stop_loss_markets and signals:
            exempt = ("market_making", "certainty_scalp")
            buy_signals = [s for s in signals if s.action == "buy" and s.signal_type not in exempt]
            if buy_signals:
                logger.info(
                    "stop_loss_cooldown_blocked",
                    ticker=ticker,
                    blocked_count=len(buy_signals),
                    blocked_types=[s.signal_type for s in buy_signals],
                )
                signals = [s for s in signals if s.action != "buy" or s.signal_type in exempt]

        # Thesis-break cooldown: only block re-entry from the same strategy that got stopped out
        if ticker in self._thesis_break_markets and signals:
            tb_strategy = self._thesis_break_markets[ticker]
            exempt = ("market_making", "settlement_ride", "certainty_scalp")
            buy_signals = [s for s in signals if s.action == "buy" and s.signal_type not in exempt and s.signal_type == tb_strategy]
            if buy_signals:
                logger.info(
                    "thesis_break_cooldown_blocked",
                    ticker=ticker,
                    blocked_count=len(buy_signals),
                    cooldown_strategy=tb_strategy,
                )
                signals = [s for s in signals if s.action != "buy" or s.signal_type in exempt or s.signal_type != tb_strategy]

        if not signals:
            # --- Averaging: check existing position for discount add ---
            if self._averager:
                position = self._position_tracker.get_position(ticker)
                if position and position.count > 0:
                    avg_signal = self._averager.evaluate(
                        position, snapshot, prediction, features
                    )
                    if avg_signal:
                        signals = [avg_signal]

            if not signals:
                reason = edge_analysis.get("decision", "No signal generated") if edge_analysis else "No signal generated"
                block_reasons = combiner.last_block_reasons
                if block_reasons:
                    reason = " | ".join(block_reasons)
                    logger.info(
                        "cycle_no_trade",
                        ticker=ticker,
                        blocks=block_reasons,
                        phase=snapshot.window_phase,
                    )
                ds.add_decision(self._cycle_count, "reject", reason)
                return

        # Guard: don't buy opposite side when already holding a position
        existing_pos = self._position_tracker.get_position(ticker)
        if existing_pos and existing_pos.count > 0:
            held_side = existing_pos.side
            before_count = len(signals)
            signals = [s for s in signals if not (s.action == "buy" and s.side != held_side)]
            blocked = before_count - len(signals)
            if blocked > 0:
                logger.info(
                    "opposite_side_blocked",
                    ticker=ticker,
                    held_side=held_side,
                    blocked_count=blocked,
                )
            if not signals:
                ds.add_decision(
                    self._cycle_count, "reject",
                    f"Opposite-side guard: holding {held_side.upper()}",
                )
                return

        # Entry price cap: drop buys above risk.max_entry_price before anything
        # acts on them (sizing, canceling the other side's resting orders)
        too_expensive = [s for s in signals if not self._risk_manager.entry_price_allowed(s)]
        if too_expensive:
            cap = self._settings.risk.max_entry_price
            logger.info(
                "entry_price_cap_blocked",
                ticker=ticker,
                max_entry_price=cap,
                blocked=[
                    f"{s.signal_type}:{s.side}@{s.suggested_price_dollars}"
                    for s in too_expensive
                ],
            )
            signals = [s for s in signals if s not in too_expensive]
            if not signals:
                ds.add_decision(
                    self._cycle_count, "reject",
                    f"Price above ${cap:.2f} entry cap: "
                    + ", ".join(
                        f"{s.signal_type} {s.side.upper()} @ {s.suggested_price_dollars}"
                        for s in too_expensive
                    ),
                )
                return

        ds.signals = [
            {"side": s.side, "type": s.signal_type, "edge": s.net_edge, "price": s.suggested_price_dollars}
            for s in signals
        ]

        # Get balance
        balance = await self._get_balance()

        # Skip market-making signals when balance is too low
        min_mm_balance = Decimal(str(self._settings.risk.min_balance_dollars * 2))
        if float(balance) < float(min_mm_balance):
            signals = [s for s in signals if s.signal_type != "market_making"]
            if not signals:
                ds.add_decision(self._cycle_count, "reject", "Balance too low for market making")
                return

        # Entry cooldown: skip buy signals if we recently filled on this market
        cooldown = self._settings.risk.entry_cooldown_seconds
        position = self._position_tracker.get_position(ticker)
        if position and position.count > 0 and cooldown > 0:
            elapsed = (datetime.now(timezone.utc) - position.last_fill_time).total_seconds()
            if elapsed < cooldown:
                buy_signals = [s for s in signals if s.action == "buy"]
                if buy_signals:
                    logger.info(
                        "entry_cooldown_active",
                        ticker=ticker,
                        elapsed=round(elapsed, 1),
                        cooldown=cooldown,
                        count=position.count,
                    )
                    # Only keep sell signals (take-profit etc), skip buys
                    signals = [s for s in signals if s.action != "buy"]
                    if not signals:
                        ds.add_decision(
                            self._cycle_count, "reject",
                            f"Entry cooldown: {round(elapsed)}s / {cooldown}s",
                        )
                        return

        # Per-cycle contract cap (with per-asset override)
        cycle_contracts_placed = 0
        max_per_cycle = self._settings.risk.max_contracts_per_cycle
        if self._settings.risk.asset_max_per_cycle:
            ticker_upper = ticker.upper()
            for asset, cap in self._settings.risk.asset_max_per_cycle.items():
                if asset.upper() in ticker_upper:
                    max_per_cycle = cap
                    break

        # Process each signal
        for signal_item in signals:
            # Per-cycle cap check
            if signal_item.action == "buy" and cycle_contracts_placed >= max_per_cycle:
                ds.add_decision(
                    self._cycle_count, "reject",
                    f"Cycle cap reached: {cycle_contracts_placed}/{max_per_cycle}",
                )
                break

            # A market making quote does not push out another strategy's waiting entry
            opposite_side = "no" if signal_item.side == "yes" else "yes"
            if (
                signal_item.signal_type == "market_making"
                and self._order_manager.has_resting_strategy_buy(ticker, opposite_side)
            ):
                ds.add_decision(
                    self._cycle_count, "reject",
                    f"No quote: an entry is waiting on {opposite_side.upper()}",
                )
                continue

            # A quote follows the price: pull the one waiting at an older price
            if (
                signal_item.signal_type == "market_making"
                and signal_item.action == "buy"
                and not self._order_manager.has_resting_entry(
                    ticker, signal_item.side, "market_making",
                    price=signal_item.suggested_price_dollars,
                )
            ):
                await self._order_manager.cancel_market_orders(
                    ticker, side=signal_item.side, signal_type="market_making"
                )

            # One waiting entry per strategy per market side: without this a
            # strategy places a fresh order every cycle while the first rests
            if (
                signal_item.action == "buy"
                and self._order_manager.has_resting_entry(
                    ticker, signal_item.side, signal_item.signal_type
                )
            ):
                ds.add_decision(
                    self._cycle_count, "reject",
                    f"Entry already waiting for {signal_item.signal_type} "
                    f"{signal_item.side.upper()}",
                )
                continue

            # Include resting orders in position count for sizing
            resting = self._order_manager.get_resting_order_count(
                ticker, signal_item.side
            )
            effective_position = abs(current_position) + resting

            # Size position
            count = self._position_sizer.size(
                signal_item,
                balance,
                self._position_tracker.total_exposure_dollars
                + self._order_manager.resting_exposure_dollars,
                effective_position,
                vol_tracker=vol_tracker,
                time_to_expiry=snapshot.time_to_expiry_seconds,
            )

            # Strategy scorecard: shrink or pause strategies that lose after fees
            if signal_item.action == "buy" and count > 0:
                scorecard_mult = self._strategy_scorecard.multiplier_for(
                    signal_item.signal_type
                )
                if scorecard_mult <= 0:
                    logger.info(
                        "strategy_scorecard_paused",
                        ticker=ticker,
                        side=signal_item.side,
                        signal_type=signal_item.signal_type,
                    )
                    ds.add_decision(
                        self._cycle_count, "reject",
                        f"Scorecard paused {signal_item.signal_type}: losing after fees",
                    )
                    continue
                if scorecard_mult < 1.0:
                    count = max(1, int(count * scorecard_mult))

            # Apply averaging tier multiplier
            if signal_item.signal_type == "averaging" and signal_item.suggested_count > 0:
                multiplier = signal_item.suggested_count / 100.0
                count = max(1, int(count * multiplier))

            # Enforce per-cycle contract cap on buy signals
            if signal_item.action == "buy":
                remaining = max_per_cycle - cycle_contracts_placed
                if count > remaining:
                    count = remaining

            if count <= 0:
                max_pos = self._settings.risk.max_position_per_market
                if self._settings.risk.asset_max_position:
                    t_upper = ticker.upper()
                    for a_sym, a_lim in self._settings.risk.asset_max_position.items():
                        if a_sym.upper() in t_upper:
                            max_pos = a_lim
                            break
                if effective_position >= max_pos:
                    reason = f"MAX POSITION: {effective_position}/{max_pos} contracts in {signal_item.side.upper()}"
                else:
                    reason = f"Size=0 for {signal_item.side} (pos={effective_position}, bal=${float(balance):.0f})"
                ds.add_decision(self._cycle_count, "reject", reason)
                continue

            ds.sizing = {"count": count, "side": signal_item.side, "price": signal_item.suggested_price_dollars}

            # Risk check
            positions = self._position_tracker.get_all_positions()
            # Convert PositionState to Position for risk manager
            position_models = [
                Position(
                    ticker=p.market_ticker,
                    market_exposure=p.count if p.side == "yes" else -p.count,
                )
                for p in positions
            ]

            decision = self._risk_manager.check(
                signal_item,
                count,
                balance,
                position_models,
                snapshot.time_to_expiry_seconds,
                current_exposure_dollars=(
                    self._position_tracker.total_exposure_dollars
                    + self._order_manager.resting_exposure_dollars
                ),
            )

            if not decision.approved:
                logger.info(
                    "trade_rejected",
                    ticker=ticker,
                    reason=decision.reason,
                )
                ds.add_decision(
                    self._cycle_count, "reject",
                    f"Risk rejected: {decision.reason}",
                )
                continue

            final_count = decision.adjusted_count or count

            # Cancel waiting orders on the other side, now that this one will be placed
            await self._order_manager.cancel_market_orders(ticker, side=opposite_side)

            # Submit order
            # The book lets paper mode simulate realistic fills; live ignores it
            order_id = await self._order_manager.submit(
                signal_item, final_count, orderbook=snapshot.orderbook
            )

            if order_id:
                if signal_item.action == "buy":
                    cycle_contracts_placed += final_count
                # Update position tracker if order filled immediately
                order_state = self._order_manager.get_order(order_id)
                if order_state and order_state.filled_count > 0:
                    filled = self._position_tracker.update_on_fill(order_state)
                    logger.info(
                        "trade_filled",
                        ticker=ticker,
                        side=signal_item.side,
                        count=filled,
                        price=signal_item.suggested_price_dollars,
                        edge=signal_item.net_edge,
                        model_prob=round(prediction.probability_yes, 4),
                        signal_type=signal_item.signal_type,
                        market_volume=local_market.get("volume"),
                        cycle=self._cycle_count,
                        spot_price=local_snapshot.get("spot_price"),
                        strike=local_snapshot.get("strike_price"),
                        mode=self._settings.mode,
                    )
                    # Orders sent with post_only=False (certainty scalp) cross the
                    # spread and pay the taker rate, not the maker rate.
                    await self._book_entry_fill(
                        order_state,
                        filled,
                        is_maker=signal_item.post_only is not False,
                        strike_price=snapshot.strike_price,
                        market_volume=local_market.get("volume"),
                    )
                else:
                    logger.info(
                        "order_resting",
                        ticker=ticker,
                        side=signal_item.side,
                        count=final_count,
                        price=signal_item.suggested_price_dollars,
                        edge=signal_item.net_edge,
                        cycle=self._cycle_count,
                    )
                    ds.add_decision(
                        self._cycle_count, "trade",
                        f"RESTING: {final_count}x {signal_item.side.upper()} @ {signal_item.suggested_price_dollars}, edge={signal_item.net_edge:.4f}",
                    )

    async def _last_hour_loop(self) -> None:
        """Strategy two's prices from before the start, and again after a hole in the feed."""
        symbol = self._settings.kalshi.assets[0].primary_symbol
        while self._running:
            if self._value_hold.prices_missing(time.time()):
                try:
                    trades = await last_hour(symbol, self._value_hold.prices.KEEP + 60)
                    self._value_hold.prices.fill(trades)
                    logger.info("last_hour_loaded", symbol=symbol, trades=len(trades))
                except Exception:
                    logger.warning("last_hour_failed", symbol=symbol, exc_info=True)
            await asyncio.sleep(60)

    async def _value_hold_signals(
        self, asset_symbol: str, snapshot: MarketSnapshot, combiner: SignalCombiner
    ) -> list[TradeSignal]:
        """Strategy two's next order for this window, if any."""
        ticker = snapshot.market_ticker
        if asset_symbol != "BTC":
            return []
        # Its first offer waits a few seconds only, so look for fills now and not
        # when the monitor loop comes round
        if self._order_manager.get_resting_order_count(ticker, "yes") or (
            self._order_manager.get_resting_order_count(ticker, "no")
        ):
            await self._process_resting_orders()
        step = self._value_hold.evaluate(
            snapshot, abs(self._position_tracker.get_market_position_count(ticker))
        )
        if step.cancel:
            await self._order_manager.cancel_market_orders(ticker)
        if step.ask_result:
            series = self._settings.kalshi.assets[0].series_ticker
            settled = await self._kalshi_rest.get_settled_markets(series, limit=5)
            self._dashboard_state.settlement_history[asset_symbol] = settled
        combiner.last_block_reasons = [step.note]
        return step.signals

    async def _book_entry_fill(
        self,
        order_state: OrderState,
        filled: int,
        *,
        is_maker: bool,
        strike_price: Decimal | None,
        market_volume: int | None,
    ) -> None:
        """Bookkeeping for ``filled`` contracts of a buy that just filled.

        Immediate and resting fills both come through here, so a buy leaves the
        same trail (trades row, fee, strike, counters) however it filled.
        """
        signal = order_state.signal
        ticker = signal.market_ticker
        self._risk_manager._trades_today += 1
        if signal.signal_type == "trend_continuation":
            self._combiner_for(ticker)._trend_detector.mark_entered(ticker)
        if signal.signal_type == "market_making":
            logger.info(
                "mm_fill",
                ticker=ticker,
                side=signal.side,
                price=signal.suggested_price_dollars,
                count=filled,
                raw_edge=signal.raw_edge,
                net_edge=signal.net_edge,
                model_prob=signal.model_probability,
                implied_prob=signal.implied_probability,
                mode=self._settings.mode,
            )
        buy_fee = EdgeDetector.compute_fee_dollars(
            filled, float(signal.suggested_price_dollars), is_maker=is_maker
        )
        self._total_fees += buy_fee
        position = self._position_tracker.get_position(ticker)
        if position:
            position.fees_paid += buy_fee
            if strike_price is not None:
                position.strike_price = Decimal(str(strike_price))
        try:
            await self._db.insert_trade(
                CompletedTrade(
                    order_id=order_state.order_id,
                    market_ticker=ticker,
                    side=signal.side,
                    action="buy",
                    count=filled,
                    price_dollars=Decimal(signal.suggested_price_dollars),
                    fees_dollars=buy_fee,
                    model_probability=signal.model_probability,
                    implied_probability=signal.implied_probability,
                    entry_time=datetime.now(timezone.utc),
                    strategy_tag=signal.signal_type,
                    market_volume=market_volume,
                    won=None,
                    mode=self._settings.mode,
                )
            )
        except Exception:
            logger.warning("trade_logging_failed", ticker=ticker, exc_info=True)
        ds = self._dashboard_state
        ds.last_trade = {
            "ticker": ticker,
            "side": signal.side,
            "count": filled,
            "price": signal.suggested_price_dollars,
            "edge": signal.net_edge,
        }
        ds.add_decision(
            self._cycle_count, "trade",
            f"TRADE: buy {filled}x {signal.side.upper()} @ "
            f"{signal.suggested_price_dollars}, edge={signal.net_edge:.4f}",
        )
        # Force-refresh balance after fill, then the dashboard's positions/risk
        await self._get_balance(force=True)
        self._update_dashboard_positions()

    async def _market_scan_loop(self) -> None:
        """Scan for new markets, polling every 1s after a market expires.

        Two triggers for fast polling:
        1. Clock-based: first 30s after :00/:15/:30/:45 boundaries
        2. Event-based: when active market count drops (expiry detected)
        Fast poll runs every 1s until each asset has a new market, for at most 90s.
        """
        from datetime import datetime, timedelta, timezone

        fast_poll_until: datetime | None = None

        while self._running:
            try:
                now = datetime.now(timezone.utc)

                # Determine if we should fast-poll
                # Fast-poll 15s before and 30s after each :00/:15/:30/:45
                seconds_in_window = (now.minute % 15) * 60 + now.second
                seconds_to_boundary = 15 * 60 - seconds_in_window
                near_boundary = seconds_in_window < 30 or seconds_to_boundary < 15
                in_fast_poll = fast_poll_until is not None and now < fast_poll_until

                if near_boundary or in_fast_poll:
                    sleep_time = 1
                else:
                    sleep_time = 10

                await asyncio.sleep(sleep_time)
                if not self._running:
                    break

                # Scan all scanners and aggregate tickers
                prev_tickers: set[str] = set()
                for scanner in self._scanners.values():
                    prev_tickers.update(scanner.active_markets.keys())

                for scanner in self._scanners.values():
                    await scanner.scan()

                new_tickers: set[str] = set()
                for scanner in self._scanners.values():
                    new_tickers.update(scanner.active_markets.keys())

                # If a market disappeared (expired), start fast polling
                lost = prev_tickers - new_tickers
                if lost:
                    fast_poll_until = datetime.now(timezone.utc) + timedelta(seconds=90)
                    logger.debug(
                        "fast_poll_triggered",
                        expired=list(lost),
                        until=fast_poll_until.isoformat(),
                    )

                    for ticker in lost:
                        await self._data_hub.forget_market(ticker)

                for ticker in new_tickers - prev_tickers:
                    logger.info("new_market_found", ticker=ticker)
                # Every active market, not only new ones: the first subscribe may have
                # failed. Markets already subscribed are skipped.
                for ticker in new_tickers:
                    await self._data_hub.subscribe_market(ticker)
                if all(scanner.active_markets for scanner in self._scanners.values()):
                    fast_poll_until = None

            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("market_scan_error")
                await asyncio.sleep(30)

    async def _position_monitor_loop(self) -> None:
        """Monitor positions and handle exits every 10 seconds."""
        while self._running:
            try:
                await asyncio.sleep(10)
                if not self._running:
                    break

                # Fills first: a waiting buy that filled is part of the position
                # the exit checks below have to judge
                await self._process_resting_orders()

                # Sync with exchange
                await self._position_tracker.sync_from_exchange()

                # Check for expired positions
                snapshots = {}
                orphaned_tickers = []
                for ticker in list(self._position_tracker._positions.keys()):
                    snap = await self._data_hub.get_snapshot(ticker)
                    if snap:
                        snapshots[ticker] = snap
                    else:
                        # No snapshot = market likely expired and removed from scanner
                        orphaned_tickers.append(ticker)

                exits = self._position_tracker.check_exits(snapshots)
                # Add orphaned tickers (no snapshot) — these are expired markets
                exits.extend(
                    t for t in orphaned_tickers if t not in exits
                )

                # Clean up completed background settlement tasks
                done = [t for t, task in self._pending_settlements.items() if task.done()]
                for t in done:
                    del self._pending_settlements[t]

                # Settle closed markets on Kalshi's own result, in paper mode too.
                # The result can take a moment, so poll in the background; a
                # poller that gives up is started again on the next pass.
                for exit_ticker in exits:
                    pos = self._position_tracker.get_position(exit_ticker)
                    if pos and exit_ticker not in self._pending_settlements:
                        exit_snap = snapshots.get(exit_ticker)
                        self._pending_settlements[exit_ticker] = asyncio.create_task(
                            self._poll_settlement(
                                exit_ticker, pos, exit_snap.volume if exit_snap else None
                            )
                        )

                # A closed market can only settle: its last book is stale, so
                # keep it away from the sell checks below.
                open_snapshots = {t: s for t, s in snapshots.items() if t not in exits}

                # Check for pre-expiry exits (sell before settlement)
                if self._settings.strategy.pre_expiry_exit_enabled:
                    pe_signals = self._position_tracker.check_pre_expiry_exits(
                        open_snapshots,
                        pre_expiry_seconds=self._settings.strategy.pre_expiry_exit_seconds,
                        min_pnl_per_contract=self._settings.strategy.pre_expiry_exit_min_pnl_cents,
                        hold_to_settle_seconds=self._settings.strategy.hold_to_settle_seconds,
                        hold_to_settle_min_profit_cents=self._settings.strategy.hold_to_settle_min_profit_cents,
                    )
                    for pe_ticker, sell_price in pe_signals:
                        await self._exit_position(
                            pe_ticker, sell_price, open_snapshots.get(pe_ticker),
                            action="pre_expiry_exit",
                            event="pre_expiry_exit_executed",
                            label="pre_expiry",
                        )

                # Check for take-profit opportunities
                if self._settings.strategy.take_profit_enabled:
                    tp_signals = self._position_tracker.check_take_profit(
                        open_snapshots, self._settings.strategy
                    )
                    for tp_ticker, sell_price in tp_signals:
                        await self._exit_position(
                            tp_ticker, sell_price, open_snapshots.get(tp_ticker),
                            action="take_profit",
                            event="take_profit_executed",
                            label="take_profit",
                        )

                # Check for stop-loss exits
                if self._settings.strategy.stop_loss_enabled:
                    sl_signals = self._position_tracker.check_stop_loss(
                        open_snapshots,
                        stop_loss_pct=self._settings.strategy.stop_loss_pct,
                        min_bid=self._settings.strategy.stop_loss_min_bid,
                        min_hold_seconds=self._settings.strategy.stop_loss_min_hold_seconds,
                        asset_stop_loss_pct=self._settings.strategy.asset_stop_loss_pct or None,
                        max_dollar_loss=self._settings.strategy.stop_loss_max_dollar_loss,
                        directional_stop_loss_pct=self._settings.strategy.directional_stop_loss_pct,
                        directional_max_dollar_loss=self._settings.strategy.directional_stop_loss_max_dollar,
                    )
                    for sl_ticker, sell_price in sl_signals:
                        await self._exit_position(
                            sl_ticker, sell_price, open_snapshots.get(sl_ticker),
                            action="stop_loss",
                            event="stop_loss_executed",
                            label="stop_loss",
                        )

                # Check for thesis breaks — sell positions where model flipped
                if self._settings.strategy.thesis_break_enabled and self._last_predictions:
                    thesis_breaks = self._position_tracker.check_thesis_breaks(
                        self._last_predictions,
                        threshold=self._settings.strategy.thesis_break_threshold,
                        min_hold_seconds=self._settings.strategy.thesis_break_min_hold_seconds,
                    )
                    for tb_ticker in thesis_breaks:
                        pos = self._position_tracker.get_position(tb_ticker)
                        snap = open_snapshots.get(tb_ticker)
                        if not pos or not snap:
                            continue
                        ob = snap.orderbook
                        exit_bid = ob.best_yes_bid if pos.side == "yes" else ob.best_no_bid
                        if exit_bid is None:
                            continue
                        await self._exit_position(
                            tb_ticker, str(exit_bid), snap,
                            action="thesis_break",
                            event="thesis_break_exit",
                            label="thesis_break",
                        )

                # Compute and push unrealized PNL to dashboard
                unrealized_pnl = self._position_tracker.compute_unrealized_pnl(snapshots)
                self._dashboard_state.risk["unrealized_pnl"] = float(unrealized_pnl)
                self._dashboard_state.risk["total_pnl"] = float(
                    self._risk_manager.session_pnl + unrealized_pnl
                )

                # Track cumulative time with open positions
                if self._position_tracker._positions:
                    self._dashboard_state.active_trading_seconds += 10

                # Quote refresh: cancel and re-quote when fair value moves >$0.03
                for qticker, pred in self._last_predictions.items():
                    mm = self._combiner_for(qticker)._market_maker
                    fair_value = Decimal(str(round(pred.probability_yes, 2)))
                    if mm.should_requote(qticker, fair_value):
                        await self._order_manager.cancel_market_orders(
                            qticker, signal_type="market_making"
                        )
                        mm.clear_quote_state(qticker)
                        logger.info(
                            "mm_requote_triggered",
                            ticker=qticker,
                            fair_value=float(fair_value),
                        )

                # Cancel stale resting orders (older than 90s)
                await self._order_manager.cancel_stale_orders(max_age_seconds=90)

                # Cleanup old terminal orders
                self._order_manager.cleanup_terminal_orders()

                # Flush any pending DB writes from this monitor cycle
                await self._db.flush()

            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("position_monitor_error")

    async def _process_resting_orders(self) -> None:
        """Book new fills on resting orders and pull orders too close to the end.

        Live mode polls Kalshi. Paper mode matches the orders against the live
        books, but only while the market is open: a closed market fills nothing.
        """
        snapshots: dict[str, MarketSnapshot] = {}
        for ticker in {o.signal.market_ticker for o in self._order_manager.get_active_orders()}:
            snap = await self._data_hub.get_snapshot(ticker)
            if self._entries_off(self._data_hub._ticker_to_symbol(ticker)) or (
                snap is not None and self._spot_is_stale(snap)
            ):
                # The strategy loop does this too, but not in a window's last minute
                await self._order_manager.cancel_market_orders(ticker)
            elif snap and snap.time_to_expiry_seconds > 0:
                snapshots[ticker] = snap
        newly_filled = await self._order_manager.check_resting_fills(
            {t: snap.orderbook for t, snap in snapshots.items()}
        )
        for filled_state in newly_filled:
            signal = filled_state.signal
            filled = self._position_tracker.update_on_fill(filled_state)
            if filled <= 0:
                continue
            logger.info(
                "resting_order_fill_detected",
                ticker=signal.market_ticker,
                side=signal.side,
                filled=filled,
                mode=self._settings.mode,
            )
            if signal.action == "buy":
                snap = snapshots.get(signal.market_ticker)
                await self._book_entry_fill(
                    filled_state,
                    filled,
                    is_maker=True,
                    strike_price=snap.strike_price if snap else None,
                    market_volume=snap.volume if snap else None,
                )

        # Near the close only better informed sellers still hit a waiting order
        for ticker in {o.signal.market_ticker for o in self._order_manager.get_active_orders()}:
            snap = snapshots.get(ticker)
            if (
                snap is None
                or snap.time_to_expiry_seconds
                < SignalCombiner.CANCEL_BEFORE_EXPIRY_SECONDS
            ):
                await self._order_manager.cancel_market_orders(ticker)

    async def _time_profile_refresh_loop(self) -> None:
        """Re-fetch Binance klines every 6 hours to keep profiles fresh."""
        while self._running:
            try:
                await asyncio.sleep(6 * 3600)
                if not self._running:
                    break
                for asset in self._settings.kalshi.assets:
                    await self._time_profiler.fetch_hourly_klines(asset.symbol + "USDT")
                logger.info("time_profile_refreshed")
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("time_profile_refresh_error")

    def _block_reentry(self, action: str, pos: PositionState) -> None:
        """Keep new entries out of a market that was just sold early."""
        if action == "take_profit":
            self._take_profit_markets[pos.market_ticker] = (
                datetime.now(timezone.utc), pos.strategy_tag
            )
        elif action == "stop_loss":
            self._stop_loss_markets.add(pos.market_ticker)
        elif action == "thesis_break":
            self._thesis_break_markets[pos.market_ticker] = pos.strategy_tag

    async def _exit_position(
        self,
        ticker: str,
        sell_price: str,
        snapshot: MarketSnapshot | None,
        *,
        action: str,
        event: str,
        label: str,
    ) -> PositionState | None:
        """Sell a position at ``sell_price`` (the current bid) and book the result.

        Selling at the bid crosses the spread, so every exit is a taker order
        and pays the taker fee. (Kalshi rejects a post_only order that would
        cross, so a post_only exit at the bid could never fill.) Only contracts
        that really sold are booked; the rest stays open and is tried again on
        the next pass. Returns the position if anything sold, else None.
        """
        pos = self._position_tracker.get_position(ticker)
        if not pos:
            return None
        # Getting out means out: a buy still waiting here would open it again
        await self._order_manager.cancel_market_orders(ticker, side=pos.side)
        order_id = await self._order_manager.submit(
            TradeSignal(
                market_ticker=ticker,
                side=pos.side,
                action="sell",
                raw_edge=0.0,
                net_edge=0.0,
                model_probability=0.0,
                implied_probability=0.0,
                confidence=1.0,
                suggested_price_dollars=sell_price,
                suggested_count=pos.count,
                timestamp=datetime.now(timezone.utc),
                signal_type=pos.strategy_tag or "directional",
                post_only=False,
            ),
            pos.count,
        )
        if not order_id:
            return None
        # If the bid moved away, do not leave a sell resting at the old price
        sold = min(await self._order_manager.cancel_remainder(order_id), pos.count)
        order_state = self._order_manager.get_order(order_id)
        if order_state:
            order_state.applied_count = order_state.filled_count
        if sold <= 0:
            logger.warning("exit_not_filled", ticker=ticker, action=action, price=sell_price)
            return None

        entry_cost = pos.avg_entry_price * sold
        entry_fees = pos.fees_paid * sold / pos.count
        sell_fee = EdgeDetector.compute_fee_dollars(sold, float(sell_price), is_maker=False)
        pnl = Decimal(sell_price) * sold - entry_cost - sell_fee - entry_fees
        if sold >= pos.count:
            self._position_tracker.remove_expired_positions([ticker])
        else:
            pos.count -= sold
            pos.fees_paid -= entry_fees
        # Before anything is awaited: the strategy loop may run in between, and must
        # not find the market both empty and open for a new entry
        self._block_reentry(action, pos)
        self._total_fees += sell_fee
        spot = float(snapshot.spot_price) if snapshot else None
        strike = (
            float(snapshot.strike_price) if snapshot and snapshot.strike_price else None
        )
        logger.info(
            event,
            ticker=ticker,
            side=pos.side,
            count=sold,
            entry_price=float(pos.avg_entry_price),
            exit_price=sell_price,
            pnl=float(pnl),
            fee=float(sell_fee),
            entry_fees=float(entry_fees),
            spot_price=spot,
            strike=strike,
            mode=self._settings.mode,
        )
        await self._book_close(
            pos, sold, pnl,
            order_id=order_id,
            action=action,
            label=label,
            price=Decimal(sell_price),
            fee=sell_fee,
            market_volume=snapshot.volume if snapshot else None,
            spot_price=spot,
            strike=strike,
        )
        return pos

    async def _book_close(
        self,
        pos: PositionState,
        count: int,
        pnl: Decimal,
        *,
        order_id: str,
        action: str,
        label: str,
        price: Decimal,
        fee: Decimal,
        market_volume: int | None = None,
        spot_price: float | None = None,
        strike: float | None = None,
        won: bool | None = None,
    ) -> None:
        """Record ``count`` closed contracts: risk counters, dashboard, trades row.

        ``pnl`` is net of entry and exit fees; ``fee`` is this row's own fee
        only (the entry fee is on the buy row).
        """
        ticker = pos.market_ticker
        self._risk_manager.record_trade(pnl)
        try:
            self._dashboard_state.add_trade_result(
                self._data_hub._ticker_to_symbol(ticker),
                label, pos.side, float(pnl), ticker,
                size_dollars=float(pos.avg_entry_price * count),
                signal_type=pos.strategy_tag,
                entry_price=float(pos.avg_entry_price),
                spot_price=spot_price,
                strike=strike,
            )
        except Exception:
            logger.warning("dashboard_trade_log_failed", ticker=ticker, exc_info=True)
        try:
            await self._db.insert_trade(
                CompletedTrade(
                    order_id=order_id,
                    market_ticker=ticker,
                    side=pos.side,
                    action=action,
                    count=count,
                    price_dollars=price,
                    fees_dollars=fee,
                    pnl_dollars=pnl,
                    entry_time=pos.entry_time,
                    exit_time=datetime.now(timezone.utc),
                    strategy_tag=pos.strategy_tag,
                    market_volume=market_volume,
                    model_probability=pos.model_probability,
                    implied_probability=pos.implied_probability,
                    won=won,
                    mode=self._settings.mode,
                )
            )
        except Exception:
            logger.warning("trade_logging_failed", ticker=ticker, action=action, exc_info=True)
        self._update_dashboard_positions()

    async def _poll_settlement(
        self, ticker: str, pos: PositionState, market_volume: int | None = None
    ) -> None:
        """Wait for Kalshi's result on a closed market, then book the settlement.

        Runs in the background. Gives up after about 20 seconds; the monitor
        loop starts it again while the position is still open.
        """
        result = None
        for attempt in range(10):
            if attempt:
                await asyncio.sleep(2)
            result = await self._kalshi_rest.get_market_result(ticker)
            if result is not None:
                break
        if result is None:
            logger.info("settlement_pending", ticker=ticker, side=pos.side, count=pos.count)
            return
        if self._position_tracker.get_position(ticker) is not pos:
            return  # already closed some other way: do not book it twice
        self._position_tracker.remove_expired_positions([ticker])

        won = result == pos.side
        payout = Decimal(pos.count) if won else Decimal("0")
        pnl = payout - pos.avg_entry_price * pos.count - pos.fees_paid
        logger.info(
            "position_settled_actual",
            ticker=ticker,
            side=pos.side,
            result=result,
            won=won,
            count=pos.count,
            entry_price=float(pos.avg_entry_price),
            fees=float(pos.fees_paid),
            pnl=float(pnl),
            mode=self._settings.mode,
        )
        logger.info(
            "calibration_data_point",
            ticker=ticker,
            side=pos.side,
            model_probability=pos.model_probability,
            implied_probability=pos.implied_probability,
            won=won,
            signal_type=pos.strategy_tag,
            entry_price=float(pos.avg_entry_price),
            mode=self._settings.mode,
        )
        await self._book_close(
            pos, pos.count, pnl,
            order_id="settlement",
            action="settle",
            label="settle",
            price=pos.avg_entry_price,
            fee=Decimal("0"),  # settling is free; the entry fee is on the buy row
            market_volume=market_volume,
            won=won,
        )

    async def _health_check_loop(self) -> None:
        """Log bot health status every 60 seconds."""
        first_run = True
        while self._running:
            try:
                if first_run:
                    # First tick after 5s so startup balance is already pushed
                    await asyncio.sleep(5)
                    first_run = False
                else:
                    await asyncio.sleep(60)
                if not self._running:
                    break

                balance = await self._get_balance()
                positions = self._position_tracker.get_all_positions()

                # Count active markets across all scanners
                total_active_markets = sum(
                    len(s.active_markets) for s in self._scanners.values()
                )
                # Collect prices from all feeds
                feed_prices = {
                    sym: float(f.latest_price or 0)
                    for sym, f in self._feeds.items()
                }
                chainlink_prices = {
                    sym: float(f.latest_price or 0)
                    for sym, f in self._chainlink_feeds.items()
                    if f.latest_price is not None
                }
                logger.info(
                    "health_check",
                    uptime_seconds=(
                        (datetime.now(timezone.utc) - self._start_time).total_seconds()
                        if self._start_time
                        else 0
                    ),
                    mode=self._settings.mode,
                    balance=float(balance),
                    positions=len(positions),
                    daily_pnl=float(self._risk_manager.daily_pnl),
                    trades_today=self._risk_manager.trades_today,
                    active_markets=total_active_markets,
                    cycles=self._cycle_count,
                    feed_prices=feed_prices,
                    chainlink_prices=chainlink_prices,
                    vol_regime=self._vol_regimes(),
                    consecutive_losses=self._risk_manager.consecutive_losses,
                )

                # Update dashboard risk/position state
                self._push_risk_to_dashboard(float(balance))
                self._dashboard_state.positions = [
                    {
                        "ticker": p.market_ticker,
                        "side": p.side,
                        "count": p.count,
                        "avg_price": str(p.avg_entry_price),
                    }
                    for p in positions
                ]

                # Fetch recent Kalshi settlement results for dashboard + outcome log
                settled_by_asset: dict[str, list[dict]] = {}
                try:
                    for asset in self._settings.kalshi.assets:
                        settled = await self._kalshi_rest.get_settled_markets(
                            asset.series_ticker, limit=20
                        )
                        settled_by_asset[asset.symbol] = settled
                        self._dashboard_state.settlement_history[asset.symbol] = settled[:5]
                except Exception:
                    pass  # Non-critical

                if self._settings.learning.record_outcomes:
                    try:
                        await self._record_outcomes(settled_by_asset)
                    except Exception:
                        logger.warning("outcome_recording_failed", exc_info=True)

                # Re-score each strategy from its own closed trades (net of fees)
                try:
                    await self._strategy_scorecard.refresh(self._db, self._settings.mode)
                except Exception:
                    logger.warning("strategy_scorecard_refresh_failed", exc_info=True)

            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("health_check_error")

    async def _get_balance(self, force: bool = False) -> Decimal:
        """Get account balance, with caching to avoid per-cycle API calls.

        Live mode: caches for 30s. Paper mode: returns fixed value instantly.
        Pass force=True to bypass cache (e.g. after a trade).
        """
        if self._settings.mode == "paper":
            paper_start = Decimal(str(self._settings.risk.max_total_exposure_dollars * 2))
            return paper_start + self._risk_manager.session_pnl

        import time
        now = time.monotonic()
        if (
            not force
            and self._cached_balance is not None
            and (now - self._balance_fetched_at) < self._balance_cache_ttl
        ):
            return self._cached_balance

        try:
            balance = await self._kalshi_rest.get_balance()
            self._cached_balance = balance
            self._balance_fetched_at = now
            return balance
        except Exception:
            logger.warning("balance_fetch_error")
            # Return stale cache if available, otherwise 0
            return self._cached_balance if self._cached_balance is not None else Decimal("0")

    def _get_other_asset_implied_prob(self, current_symbol: str) -> float | None:
        """Get the implied YES probability from the other asset's orderbook cache.

        Returns None when only one asset is active or data is unavailable.
        """
        for symbol, scanner in self._scanners.items():
            if symbol == current_symbol:
                continue
            market = scanner.get_current_market()
            if market is None:
                continue
            ob = self._data_hub.latest_book(market.ticker)
            if ob is None:
                continue
            implied = ob.implied_yes_prob
            if implied is not None:
                return float(implied)
        return None

    def _vol_regimes(self) -> str:
        """Volatility regime per asset, for example "BTC normal, ETH high"."""
        regimes = {s: t.current_regime for s, t in self._vol_trackers.items()}
        if len(regimes) == 1:
            return next(iter(regimes.values()))
        return ", ".join(f"{symbol} {regime}" for symbol, regime in regimes.items())

    def _push_risk_to_dashboard(self, balance: float | None = None) -> None:
        """Build and push risk stats to dashboard state.

        If *balance* is None, uses the cached balance (paper mode calculates it,
        live mode falls back to the last cached value).
        """
        if balance is None:
            if self._settings.mode == "paper":
                paper_start = Decimal(str(self._settings.risk.max_total_exposure_dollars * 2))
                balance = float(paper_start + self._risk_manager.session_pnl)
            elif self._cached_balance is not None:
                balance = float(self._cached_balance)
            else:
                balance = self._dashboard_state.risk.get("balance", 0.0)

        prev_unrealized = self._dashboard_state.risk.get("unrealized_pnl", 0.0)
        daily_pnl = float(self._risk_manager.daily_pnl)
        session_pnl = float(self._risk_manager.session_pnl)
        self._dashboard_state.risk = {
            "balance": balance,
            "daily_pnl": daily_pnl,
            "unrealized_pnl": prev_unrealized,
            "total_pnl": session_pnl + prev_unrealized,
            "trades_today": self._risk_manager.trades_today,
            "consecutive_losses": self._risk_manager.consecutive_losses,
            "consecutive_wins": self._risk_manager.consecutive_wins,
            "win_rate": self._risk_manager.win_rate,
            "total_settled": self._risk_manager.total_settled,
            "last_pnl": float(self._risk_manager.last_pnl) if self._risk_manager.last_pnl is not None else None,
            "vol_regime": self._vol_regimes(),
            "exposure": float(self._position_tracker.total_exposure_dollars),
            "total_fees": float(self._total_fees),
            "daily_pnl_peak": float(self._risk_manager.daily_pnl_peak),
        }

    async def switch_mode(self, target_mode: str) -> dict:
        """Switch between paper and live mode at runtime.

        Returns a dict with status info for the dashboard API response.
        Requires zero open positions as a safety gate.
        """
        if target_mode not in ("paper", "live"):
            return {"error": f"Invalid mode: {target_mode}", "mode": self._settings.mode}

        if target_mode == self._settings.mode:
            return {"mode": self._settings.mode, "message": "Already in this mode"}

        old_mode = self._settings.mode
        if self._value_hold is not None:
            return {"error": "Strategy two runs in paper mode only", "mode": old_mode}
        if isinstance(self._auth, NoKey):
            return {"error": "This bot runs without a Kalshi key: paper only", "mode": old_mode}

        # Load appropriate settings file
        config_path = LIVE_SETTINGS if target_mode == "live" else PAPER_SETTINGS
        try:
            new_settings = load_settings(config_path)
        except Exception:
            logger.exception(
                "mode_switch_config_load_error", target_mode=target_mode,
            )
            return {"error": "Failed to load config", "mode": old_mode}
        if new_settings.strategy.profile != "classic":
            return {"error": f"{config_path} is set to strategy two: restart", "mode": old_mode}

        # Build new components before mutating state (fail-safe: if creation
        # throws, the bot stays in the old mode with no partial mutation).
        try:
            new_sizer = PositionSizer(
                new_settings.risk, strategy_config=new_settings.strategy,
            )
            new_risk_mgr = RiskManager(new_settings.risk)
        except Exception:
            logger.exception(
                "mode_switch_component_error", target_mode=target_mode,
            )
            return {
                "error": "Failed to create risk components",
                "mode": old_mode,
            }

        # Today's losses in the new mode still count toward its daily limits
        await self._restore_risk_state(new_risk_mgr, target_mode)

        # Checked last: nothing is awaited between here and the switch
        # Safety gate: require zero open positions
        if self._position_tracker.position_count > 0:
            return {
                "error": "Cannot switch mode with open positions",
                "mode": self._settings.mode,
                "open_positions": self._position_tracker.position_count,
            }

        # Safety gate: require no active orders
        active_orders = self._order_manager.get_active_orders()
        if active_orders:
            return {
                "error": "Cannot switch mode with active orders",
                "mode": self._settings.mode,
                "active_orders": len(active_orders),
            }

        # --- Point of no return: apply all mutations atomically ---

        # Apply mode and config
        self._settings.mode = target_mode
        self._settings.strategy = new_settings.strategy
        self._settings.risk = new_settings.risk
        self._data_hub._strategy_config = new_settings.strategy
        self._data_hub._max_spot_age_seconds = new_settings.risk.max_spot_age_seconds

        # Flip paper_mode on execution components
        self._order_manager._paper_mode = (target_mode == "paper")
        self._position_tracker._paper_mode = (target_mode == "paper")

        # Clear balance cache
        self._cached_balance = None
        self._balance_fetched_at = 0.0

        # Swap in pre-built components
        self._position_sizer = new_sizer
        self._risk_manager = new_risk_mgr
        # Paper and live results are scored separately; start the new mode clean
        self._settings.scorecard = new_settings.scorecard
        self._settings.fees = new_settings.fees
        EdgeDetector.configure_fees(
            new_settings.fees.taker_rate,
            new_settings.fees.maker_rate,
            new_settings.fees.rounding_dollars,
        )
        self._strategy_scorecard = StrategyScorecard(new_settings.scorecard)

        # Update dashboard state
        self._dashboard_state.mode = target_mode
        self._dashboard_state.startup_config = {
            "mode": target_mode,
            "strategy": self._settings.strategy.model_dump(),
            "risk": self._settings.risk.model_dump(),
            "features": self._settings.features.model_dump(),
            "averaging": self._settings.averaging.model_dump(),
        }

        # Sync strategy toggles to match new config
        self._dashboard_state.strategy_toggles = {
            "directional": self._settings.strategy.directional_enabled,
            "fomo": self._settings.strategy.fomo_enabled,
            "certainty_scalp": self._settings.strategy.certainty_scalp_enabled,
            "settlement_ride": self._settings.strategy.settlement_ride_enabled,
            "trend_continuation": self._settings.strategy.trend_continuation_enabled,
            "market_making": self._settings.strategy.use_market_maker,
            "phase_filter": self._settings.strategy.phase_filter_enabled,
            "trend_guard": self._settings.strategy.trend_guard_enabled,
            "mm_vol_filter": self._settings.strategy.mm_vol_filter_enabled,
            "ppe_filter": self._settings.strategy.ppe_filter_enabled,
            "tc_extreme_vol_filter": self._settings.strategy.tc_extreme_vol_filter_enabled,
        }

        # Reset session accumulators for a clean slate
        self._total_fees = Decimal("0")
        self._thesis_break_markets = {}
        self._take_profit_markets = {}
        self._stop_loss_markets = set()

        # Reset dashboard session state
        self._dashboard_state.per_asset_pnl = {}
        self._dashboard_state.trade_history = {}
        self._dashboard_state.active_trading_seconds = 0.0
        self._dashboard_state.recent_decisions.clear()
        # Clear in place: the feature engine and signal code hold this same dict
        self._dashboard_state.settlement_history.clear()
        self._signal_combiners = self._build_signal_combiners(new_settings.strategy)
        self._dashboard_state.positions = []
        self._dashboard_state.last_trade = {}
        self._dashboard_state.signals = []
        self._dashboard_state.per_asset = {}
        self._dashboard_state.market = {}
        self._dashboard_state.snapshot = {}
        self._dashboard_state.features = {}
        self._dashboard_state.prediction = {}
        self._dashboard_state.edge = {}
        self._dashboard_state.fomo = {}
        self._dashboard_state.sizing = {}
        self._dashboard_state.health = {}

        # Immediately refresh balance and push risk stats so the dashboard
        # doesn't show stale/empty data until the next health check (~60s).
        try:
            fresh_balance = await self._get_balance(force=True)
            self._push_risk_to_dashboard(float(fresh_balance))
        except Exception:
            logger.warning("mode_switch_balance_refresh_failed", exc_info=True)
            # Fallback: push zeroed risk dict so at least structure exists
            self._push_risk_to_dashboard(0.0)

        logger.info(
            "mode_switched", old_mode=old_mode, new_mode=target_mode,
            session_reset=True,
        )

        return {"mode": target_mode, "previous_mode": old_mode}

    def _update_dashboard_positions(self) -> None:
        """Push current positions and risk stats to the dashboard immediately."""
        positions = self._position_tracker.get_all_positions()
        self._dashboard_state.positions = [
            {
                "ticker": p.market_ticker,
                "side": p.side,
                "count": p.count,
                "avg_price": str(p.avg_entry_price),
            }
            for p in positions
        ]
        self._push_risk_to_dashboard()

    async def shutdown(self) -> None:
        """Graceful shutdown: cancel orders, close connections, persist state."""
        # Not keyed on _running: the signal handler clears that before we get here
        if self._shutdown_started:
            return
        self._shutdown_started = True
        self._running = False

        logger.info("bot_shutting_down")

        # Cancel all open orders
        try:
            canceled = await self._order_manager.cancel_all()
            if canceled:
                logger.info("orders_canceled_on_shutdown", count=canceled)
        except Exception:
            logger.exception("shutdown_cancel_error")

        # Stop dashboard
        if self._dashboard_server:
            try:
                await self._dashboard_server.stop()
            except Exception:
                logger.exception("shutdown_dashboard_error")

        # Stop waiting for settlement results: they need the API and database
        for task in self._pending_settlements.values():
            task.cancel()

        # Close data sources
        try:
            await self._data_hub.stop()
        except Exception:
            logger.exception("shutdown_data_hub_error")

        # Close database
        try:
            await self._db.close()
        except Exception:
            logger.exception("shutdown_db_error")

        logger.info(
            "bot_stopped",
            total_cycles=self._cycle_count,
            uptime_seconds=(
                (datetime.now(timezone.utc) - self._start_time).total_seconds()
                if self._start_time
                else 0
            ),
        )

    def _setup_signal_handlers(self) -> None:
        """Register SIGINT/SIGTERM for graceful shutdown."""
        loop = asyncio.get_running_loop()

        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(
                sig,
                lambda: asyncio.create_task(self._handle_signal()),
            )

    async def _handle_signal(self) -> None:
        """Handle shutdown signal."""
        logger.info("shutdown_signal_received")
        self._running = False
        # Cancel all running tasks
        for task in asyncio.all_tasks():
            if task != asyncio.current_task():
                task.cancel()


def configure_logging(settings: BotSettings) -> None:
    """Configure structured logging."""
    log_level = settings.logging.level.upper()

    # Ensure log directory exists
    log_file = settings.logging.file
    Path(log_file).parent.mkdir(parents=True, exist_ok=True)

    if settings.logging.format == "json":
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer()

    # Open persistent log file (append mode, line-buffered)
    log_fh = open(log_file, "a", buffering=1)  # noqa: SIM115

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            structlog._log_levels.NAME_TO_LEVEL[log_level.lower()]
        ),
        context_class=dict,
        logger_factory=structlog.WriteLoggerFactory(file=log_fh),
        cache_logger_on_first_use=True,
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="kalshi-bot",
        description="Kalshi Bitcoin 15-minute binary options trading bot",
    )
    parser.add_argument(
        "-v", "--version",
        action="version",
        version="kalshi-btc-bot 0.1.0",
    )
    parser.add_argument(
        "-c", "--config",
        default=None,
        help="path to settings YAML file (default: config/settings.live.yaml with "
        "--mode live, otherwise config/settings.yaml)",
    )
    parser.add_argument(
        "-m", "--mode",
        choices=["paper", "live"],
        default=None,
        help="trading mode — overrides config file",
    )
    parser.add_argument(
        "-l", "--log-level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        default=None,
        help="log level — overrides config file",
    )
    parser.add_argument(
        "--max-exposure",
        type=float,
        default=None,
        help="max total exposure in dollars — overrides config file",
    )
    parser.add_argument(
        "--max-daily-loss",
        type=float,
        default=None,
        help="max daily loss in dollars — overrides config file",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="shortcut for --mode paper",
    )
    return parser


def main() -> None:
    """CLI entry point."""
    parser = build_parser()
    args = parser.parse_args()

    # Load config from YAML. Live mode gets the live limits: the paper file allows
    # ten times the position size and a hundred times the daily loss.
    config_path = args.config or (LIVE_SETTINGS if args.mode == "live" else PAPER_SETTINGS)
    settings = load_settings(config_path)

    # Apply --dry-run default (overridden by explicit --mode)
    if args.dry_run:
        if args.mode is None:
            settings.mode = "paper"

    # Apply explicit CLI overrides
    if args.mode is not None:
        settings.mode = args.mode
    if args.log_level is not None:
        settings.logging.level = args.log_level
    if args.max_exposure is not None:
        settings.risk.max_total_exposure_dollars = args.max_exposure
    if args.max_daily_loss is not None:
        settings.risk.max_daily_loss_dollars = args.max_daily_loss

    # Configure logging
    configure_logging(settings)

    logger.info(
        "kalshi_btc_bot_starting",
        mode=settings.mode,
        config=config_path,
        assets=[a.symbol for a in settings.kalshi.assets],
        min_edge=settings.strategy.min_edge_threshold,
        kelly_fraction=settings.risk.kelly_fraction,
    )

    # Create and run bot
    bot = TradingBot(settings)

    try:
        asyncio.run(bot.start())
    except KeyboardInterrupt:
        logger.info("keyboard_interrupt")
    except Exception:
        logger.exception("fatal_error")
        sys.exit(1)


if __name__ == "__main__":
    main()
