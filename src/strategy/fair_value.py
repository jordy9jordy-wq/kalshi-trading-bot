"""Statistical fair value for binary options on BTC price."""

from __future__ import annotations

import math
import re
from decimal import Decimal

import numpy as np

STRIKE_PATTERN = re.compile(r"\$([0-9,]+\.?\d*)")

# Kalshi's 15-minute crypto markets settle on the average of the 60 one-second
# index values before the close, not on the last price.
SETTLEMENT_AVG_SECONDS = 60.0


def parse_strike_price(yes_sub_title: str) -> Decimal | None:
    """Parse strike from market title like '$66,357.71 or above'.

    Returns the strike price as Decimal, or None if unparseable.
    """
    match = STRIKE_PATTERN.search(yes_sub_title)
    if not match:
        return None
    try:
        return Decimal(match.group(1).replace(",", ""))
    except Exception:
        return None


def _normal_cdf(x: float) -> float:
    """Standard normal CDF using math.erf (no scipy needed)."""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def compute_fair_value(
    spot_price: float,
    strike_price: float,
    realized_vol: float,
    time_to_expiry_seconds: float,
    n_price_ticks: int,
    price_window_seconds: float = 300.0,
    settlement_avg_seconds: float = SETTLEMENT_AVG_SECONDS,
    realized_avg_price: float | None = None,
) -> float | None:
    """Compute P(settlement price > strike) using a log-normal model.

    The settlement price is the average of the index over the final
    ``settlement_avg_seconds`` before expiry. Averaging removes part of the
    remaining uncertainty:

    - Before the averaging window opens (T >= W) the variance of the average
      is sigma^2 * (T - 2W/3) instead of sigma^2 * T.
    - Inside the window (T < W) the part already observed is locked in. The
      expected average is a blend of the observed mean and spot, and only the
      unobserved part still moves: variance sigma^2 * T^3 / (3 W^2).

    Pass ``settlement_avg_seconds=0`` for a plain last-price digital.

    Args:
        spot_price: Current spot price.
        strike_price: Market strike price (the threshold).
        realized_vol: Std dev of per-tick log returns (from volatility_realized).
        time_to_expiry_seconds: Seconds until market settles.
        n_price_ticks: Number of price ticks in the vol estimation window.
        price_window_seconds: Duration of the vol estimation window (default 300s).
        settlement_avg_seconds: Length W of the settlement averaging window.
        realized_avg_price: Mean price over the part of the averaging window
            already observed (only used when T < W). Defaults to spot.

    Returns:
        Fair value probability P(settlement > strike), or None if inputs are invalid.
    """
    if spot_price <= 0 or strike_price <= 0 or time_to_expiry_seconds <= 0:
        return None
    if realized_vol <= 0 or n_price_ticks < 10:
        return None

    # Per-tick vol → per-second vol → scale to remaining time
    # tick_rate = ticks / seconds in the estimation window
    tick_rate = n_price_ticks / price_window_seconds
    if tick_rate <= 0:
        return None

    # Per-second variance of log-price
    var_per_second = realized_vol**2 * tick_rate
    t = time_to_expiry_seconds
    w = max(0.0, settlement_avg_seconds)
    expected_price = spot_price

    if w <= 0:
        variance = var_per_second * t
    elif t >= w:
        variance = var_per_second * (t - 2.0 * w / 3.0)
    else:
        observed = spot_price
        if realized_avg_price and realized_avg_price > 0:
            observed = realized_avg_price
        expected_price = ((w - t) * observed + t * spot_price) / w
        variance = var_per_second * t**3 / (3.0 * w**2)

    sigma_t = math.sqrt(variance) if variance > 0 else 0.0

    if sigma_t <= 0:
        return None

    # d = ln(E[settle]/K) / σ_T   (zero drift for short horizons)
    d = math.log(expected_price / strike_price) / sigma_t

    fair_value = _normal_cdf(d)

    # Clamp to avoid extreme values
    return max(0.02, min(0.98, fair_value))


def compute_fair_value_from_prices(
    spot_price: float,
    strike_price: float,
    price_history: np.ndarray,
    time_to_expiry_seconds: float,
    price_window_seconds: float = 300.0,
) -> float | None:
    """Convenience wrapper that computes vol from raw price history.

    Args:
        spot_price: Current spot price.
        strike_price: Market strike price.
        price_history: Array of recent BTC prices (e.g. 5-min history).
        time_to_expiry_seconds: Seconds until settlement.
        price_window_seconds: Duration covered by price_history.

    Returns:
        Fair value probability, or None if insufficient data.
    """
    if len(price_history) < 20:
        return None

    log_returns = np.diff(np.log(price_history.astype(float)))
    if len(log_returns) == 0:
        return 0.5

    realized_vol = float(np.std(log_returns))

    # Inside the settlement averaging window, part of the average is already
    # known: the mean of the prices seen since the window opened.
    realized_avg_price = None
    elapsed = SETTLEMENT_AVG_SECONDS - time_to_expiry_seconds
    if 0 < elapsed and price_window_seconds > 0:
        n_recent = int(round(len(price_history) * min(1.0, elapsed / price_window_seconds)))
        if n_recent >= 1:
            realized_avg_price = float(np.mean(price_history[-n_recent:].astype(float)))

    return compute_fair_value(
        spot_price=spot_price,
        strike_price=strike_price,
        realized_vol=realized_vol,
        time_to_expiry_seconds=time_to_expiry_seconds,
        n_price_ticks=len(price_history),
        price_window_seconds=price_window_seconds,
        realized_avg_price=realized_avg_price,
    )
