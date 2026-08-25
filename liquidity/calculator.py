"""Liquidity Score Calculator.

Calculates a 0-10 liquidity score for options based on:
- Trading volume
- Open interest
- Bid-ask spread
- Bid/Ask depth (quantity)
- Recent trading activity

The score is a weighted combination of normalized components.
Weights are configurable to allow tuning.

IMPORTANT: This liquidity score is calculated by this application.
It is NOT an official NSE/Kite metric.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class LiquidityConfig:
    """Configuration for liquidity score weights.
    
    All weights should sum to 1.0 (100%).
    """
    # Weight allocations (must sum to 1.0)
    volume_weight: float = 0.25       # Trading volume contribution
    oi_weight: float = 0.20           # Open interest contribution
    spread_weight: float = 0.30       # Bid-ask spread contribution (most important)
    depth_weight: float = 0.15        # Bid/Ask quantity depth
    activity_weight: float = 0.10     # Recent activity (volume/OI ratio)
    
    # Thresholds for normalization (can be tuned per index)
    volume_excellent: int = 20000     # Volume >= this = 100% score
    volume_good: int = 5000           # Volume >= this = ~60% score
    volume_minimum: int = 500         # Volume < this = low score
    
    oi_excellent: int = 200000        # OI >= this = 100% score  
    oi_good: int = 50000              # OI >= this = ~60% score
    oi_minimum: int = 5000            # OI < this = low score
    
    spread_excellent_pct: float = 0.3   # Spread <= 0.3% of LTP = 100%
    spread_good_pct: float = 1.0        # Spread <= 1% = ~60%
    spread_bad_pct: float = 3.0         # Spread >= 3% = 0%
    
    depth_excellent: int = 5000       # Bid+Ask qty >= this = 100%
    depth_good: int = 1000            # Bid+Ask qty >= this = ~60%
    depth_minimum: int = 100          # Qty < this = low
    
    activity_excellent: float = 0.5   # Vol/OI ratio >= this = high activity
    activity_good: float = 0.1        # Vol/OI ratio >= this = normal
    
    def validate(self) -> bool:
        """Check if weights sum to approximately 1.0."""
        total = (
            self.volume_weight +
            self.oi_weight +
            self.spread_weight +
            self.depth_weight +
            self.activity_weight
        )
        return 0.99 <= total <= 1.01


# Default configuration
DEFAULT_LIQUIDITY_CONFIG = LiquidityConfig()


def _normalize_score(value: float, minimum: float, good: float, excellent: float) -> float:
    """Normalize a value to 0-10 scale using thresholds.
    
    Args:
        value: The raw value to normalize.
        minimum: Below this = 0.
        good: At this level = 6.
        excellent: At or above this = 10.
        
    Returns:
        Score from 0 to 10.
    """
    if value <= 0:
        return 0.0
    
    if value >= excellent:
        return 10.0
    
    if value >= good:
        # Linear interpolation from 6 to 10
        return 6.0 + 4.0 * (value - good) / (excellent - good)
    
    if value >= minimum:
        # Linear interpolation from 1 to 6
        return 1.0 + 5.0 * (value - minimum) / (good - minimum)
    
    # Below minimum
    return max(0.0, value / minimum)


def _normalize_spread(spread_pct: float, config: LiquidityConfig) -> float:
    """Normalize spread percentage to 0-10 (lower spread = higher score).
    
    Args:
        spread_pct: Spread as percentage of LTP.
        config: Liquidity configuration.
        
    Returns:
        Score from 0 to 10 (10 = excellent/tight spread).
    """
    if spread_pct <= 0:
        return 10.0  # Zero spread = perfect
    
    if spread_pct <= config.spread_excellent_pct:
        return 10.0
    
    if spread_pct <= config.spread_good_pct:
        # Linear interpolation from 10 to 6
        return 10.0 - 4.0 * (spread_pct - config.spread_excellent_pct) / (config.spread_good_pct - config.spread_excellent_pct)
    
    if spread_pct <= config.spread_bad_pct:
        # Linear interpolation from 6 to 0
        return 6.0 - 6.0 * (spread_pct - config.spread_good_pct) / (config.spread_bad_pct - config.spread_good_pct)
    
    return 0.0


def calculate_liquidity_score(
    volume: float | int,
    oi: float | int,
    bid: float,
    ask: float,
    ltp: float,
    bid_qty: int = 0,
    ask_qty: int = 0,
    config: LiquidityConfig | None = None,
) -> dict[str, Any]:
    """Calculate liquidity score for an option.
    
    Args:
        volume: Trading volume for the day.
        oi: Open interest.
        bid: Best bid price.
        ask: Best ask price.
        ltp: Last traded price.
        bid_qty: Quantity at best bid.
        ask_qty: Quantity at best ask.
        config: Optional custom configuration.
        
    Returns:
        Dict with:
        - score: 0-10 overall liquidity score
        - label: Human readable label (Excellent/Good/Moderate/Low/Poor)
        - details: Explanation of the score
        - components: Individual component scores
        - warning: Any liquidity warnings
    """
    if config is None:
        config = DEFAULT_LIQUIDITY_CONFIG
    
    # Safe conversions
    volume = float(volume or 0)
    oi = float(oi or 0)
    bid = float(bid or 0)
    ask = float(ask or 0)
    ltp = float(ltp or 0)
    bid_qty = int(bid_qty or 0)
    ask_qty = int(ask_qty or 0)
    
    # Calculate spread
    spread = ask - bid if ask > 0 and bid > 0 else 0
    spread_pct = (spread / ltp * 100) if ltp > 0 else 100.0
    
    # Calculate activity ratio (volume / OI)
    activity_ratio = (volume / oi) if oi > 0 else 0
    
    # Calculate total depth
    total_depth = bid_qty + ask_qty
    
    # Normalize each component to 0-10
    volume_score = _normalize_score(
        volume,
        config.volume_minimum,
        config.volume_good,
        config.volume_excellent
    )
    
    oi_score = _normalize_score(
        oi,
        config.oi_minimum,
        config.oi_good,
        config.oi_excellent
    )
    
    spread_score = _normalize_spread(spread_pct, config)
    
    depth_score = _normalize_score(
        total_depth,
        config.depth_minimum,
        config.depth_good,
        config.depth_excellent
    )
    
    activity_score = _normalize_score(
        activity_ratio,
        0.01,  # minimum
        config.activity_good,
        config.activity_excellent
    )
    
    # Calculate weighted score
    total_score = (
        volume_score * config.volume_weight +
        oi_score * config.oi_weight +
        spread_score * config.spread_weight +
        depth_score * config.depth_weight +
        activity_score * config.activity_weight
    )
    
    # Round to 1 decimal
    total_score = round(total_score, 1)
    
    # Determine label
    if total_score >= 8.0:
        label = "Excellent"
        emoji = "🟢"
    elif total_score >= 6.0:
        label = "Good"
        emoji = "🟢"
    elif total_score >= 4.0:
        label = "Moderate"
        emoji = "🟡"
    elif total_score >= 2.0:
        label = "Low"
        emoji = "🔴"
    else:
        label = "Poor"
        emoji = "🔴"
    
    # Build details message
    details_parts = []
    
    if volume_score < 4:
        details_parts.append(f"Low volume ({int(volume):,})")
    
    if oi_score < 4:
        details_parts.append(f"Low OI ({int(oi):,})")
    
    if spread_score < 4:
        details_parts.append(f"Wide spread ({spread_pct:.2f}%)")
    
    if depth_score < 4:
        details_parts.append(f"Thin depth ({total_depth:,} lots)")
    
    if not details_parts:
        if total_score >= 8:
            details = "Excellent liquidity - tight spreads, good depth"
        elif total_score >= 6:
            details = "Good liquidity - acceptable for trading"
        else:
            details = "Moderate liquidity - watch execution"
    else:
        details = "; ".join(details_parts)
    
    # Generate warning if liquidity is problematic
    warning = None
    if total_score < 4:
        warning = "⚠️ LOW LIQUIDITY: Execution may be difficult. Consider more liquid strikes."
    elif spread_score < 3:
        warning = "⚠️ WIDE SPREAD: Significant slippage risk on entry/exit."
    
    return {
        "score": total_score,
        "label": f"{emoji} {label}",
        "details": details,
        "warning": warning,
        "components": {
            "volume": round(volume_score, 1),
            "oi": round(oi_score, 1),
            "spread": round(spread_score, 1),
            "depth": round(depth_score, 1),
            "activity": round(activity_score, 1),
        },
        "raw": {
            "volume": int(volume),
            "oi": int(oi),
            "spread": round(spread, 2),
            "spread_pct": round(spread_pct, 2),
            "bid_qty": bid_qty,
            "ask_qty": ask_qty,
            "activity_ratio": round(activity_ratio, 3),
        },
    }


def liquidity_affects_decision(liquidity_result: dict[str, Any]) -> tuple[bool, str]:
    """Check if liquidity should override or warn on a trading decision.
    
    Args:
        liquidity_result: Result from calculate_liquidity_score().
        
    Returns:
        Tuple of (should_wait, reason).
        should_wait=True means the decision should be WAIT due to liquidity.
    """
    score = liquidity_result.get("score", 0)
    
    if score < 3:
        return True, "Selected option has very poor liquidity. Execution risk is high."
    
    if score < 4:
        return True, "Selected option has low liquidity. Consider more liquid strikes."
    
    spread_score = liquidity_result.get("components", {}).get("spread", 10)
    if spread_score < 3:
        return True, "Bid-ask spread is too wide. Slippage risk on entry/exit."
    
    return False, ""
