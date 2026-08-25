"""Decision Engine for CE/PE/WAIT market analysis.

Analyzes multiple confirmations to determine market setup:
- 15M trend direction
- 5M setup confirmation
- Support/Resistance levels
- Indicators: MA20/50, Supertrend, RSI, ADX, +DI/-DI, VWAP, Volume, Pivots
- Option chain: OI, Change OI, Volume
- CE vs PE strength comparison

Final output: CE SETUP / PE SETUP / WAIT
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional
from enum import Enum


class MarketSignal(Enum):
    """Market signal types."""
    CE = "CE"
    PE = "PE"
    WAIT = "WAIT"


@dataclass
class MarketDecision:
    """Final market analysis decision."""
    signal: MarketSignal
    confidence: str  # High / Medium / Low
    summary: str
    reason: str
    confirmations: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    
    # Individual analysis components
    trend_15m: str = "neutral"  # bullish / bearish / sideways
    setup_5m: str = "none"  # breakout / breakdown / range
    trend_strength: str = "weak"  # strong / moderate / weak
    momentum: str = "neutral"  # bullish / bearish / neutral
    ce_strength: float = 0.0
    pe_strength: float = 0.0
    
    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON response."""
        return {
            "signal": self.signal.value,
            "confidence": self.confidence,
            "summary": self.summary,
            "reason": self.reason,
            "confirmations": self.confirmations,
            "conflicts": self.conflicts,
            "trend_15m": self.trend_15m,
            "setup_5m": self.setup_5m,
            "trend_strength": self.trend_strength,
            "momentum": self.momentum,
            "ce_strength": round(self.ce_strength, 2),
            "pe_strength": round(self.pe_strength, 2),
        }


def _analyze_trend(
    candles_15m: list[dict[str, Any]],
    indicators_15m: dict[str, Any],
    spot_price: float
) -> tuple[str, list[str], list[str]]:
    """Analyze 15-minute trend direction.
    
    Returns:
        Tuple of (trend, confirmations, conflicts)
    """
    confirmations = []
    conflicts = []
    bullish_points = 0
    bearish_points = 0
    
    if not candles_15m or not indicators_15m:
        return "neutral", [], ["Insufficient 15M data"]
    
    # MA20/MA50 analysis
    ma20 = indicators_15m.get("ma20")
    ma50 = indicators_15m.get("ma50")
    
    if ma20 and ma50:
        if spot_price > ma20 > ma50:
            confirmations.append("Price above MA20 > MA50 (bullish structure)")
            bullish_points += 2
        elif spot_price < ma20 < ma50:
            confirmations.append("Price below MA20 < MA50 (bearish structure)")
            bearish_points += 2
        elif spot_price > ma20:
            confirmations.append("Price above MA20")
            bullish_points += 1
        elif spot_price < ma20:
            confirmations.append("Price below MA20")
            bearish_points += 1
        else:
            conflicts.append("Price at MA20 (indecision)")
    
    # Supertrend
    st_trend = indicators_15m.get("supertrend_trend")
    st_value = indicators_15m.get("supertrend")
    
    if st_trend:
        if st_trend == "bullish":
            confirmations.append("Supertrend bullish")
            bullish_points += 2
        else:
            confirmations.append("Supertrend bearish")
            bearish_points += 2
    
    # ADX + DI
    adx = indicators_15m.get("adx14")
    plus_di = indicators_15m.get("plus_di")
    minus_di = indicators_15m.get("minus_di")
    
    if adx and plus_di and minus_di:
        if adx >= 25:
            if plus_di > minus_di:
                confirmations.append(f"Strong trend: ADX={adx:.0f}, +DI > -DI (bullish)")
                bullish_points += 2
            else:
                confirmations.append(f"Strong trend: ADX={adx:.0f}, -DI > +DI (bearish)")
                bearish_points += 2
        elif adx >= 20:
            if plus_di > minus_di:
                confirmations.append(f"Moderate trend: ADX={adx:.0f}, +DI > -DI")
                bullish_points += 1
            else:
                confirmations.append(f"Moderate trend: ADX={adx:.0f}, -DI > +DI")
                bearish_points += 1
        else:
            conflicts.append(f"Weak/sideways trend: ADX={adx:.0f}")
    
    # Determine overall trend
    diff = bullish_points - bearish_points
    
    if diff >= 3:
        return "bullish", confirmations, conflicts
    elif diff <= -3:
        return "bearish", confirmations, conflicts
    else:
        if not conflicts:
            conflicts.append("Mixed signals in 15M trend")
        return "sideways", confirmations, conflicts


def _analyze_setup(
    candles_5m: list[dict[str, Any]],
    indicators_5m: dict[str, Any],
    trend_15m: str,
    spot_price: float
) -> tuple[str, list[str], list[str]]:
    """Analyze 5-minute setup for confirmation.
    
    Returns:
        Tuple of (setup, confirmations, conflicts)
    """
    confirmations = []
    conflicts = []
    
    if not candles_5m or not indicators_5m:
        return "none", [], ["Insufficient 5M data"]
    
    # RSI analysis
    rsi = indicators_5m.get("rsi14")
    if rsi:
        if trend_15m == "bullish":
            if 50 <= rsi <= 70:
                confirmations.append(f"RSI={rsi:.0f} confirming bullish momentum")
            elif rsi < 40:
                conflicts.append(f"RSI={rsi:.0f} diverging from bullish trend")
            elif rsi > 75:
                conflicts.append(f"RSI={rsi:.0f} overbought warning")
        elif trend_15m == "bearish":
            if 30 <= rsi <= 50:
                confirmations.append(f"RSI={rsi:.0f} confirming bearish momentum")
            elif rsi > 60:
                conflicts.append(f"RSI={rsi:.0f} diverging from bearish trend")
            elif rsi < 25:
                conflicts.append(f"RSI={rsi:.0f} oversold warning")
        else:
            if 45 <= rsi <= 55:
                confirmations.append(f"RSI={rsi:.0f} neutral (range-bound)")
    
    # VWAP analysis
    vwap = indicators_5m.get("vwap")
    if vwap and spot_price:
        vwap_diff_pct = ((spot_price - vwap) / vwap) * 100 if vwap > 0 else 0
        
        if trend_15m == "bullish" and spot_price > vwap:
            confirmations.append(f"Price {vwap_diff_pct:+.2f}% above VWAP")
        elif trend_15m == "bearish" and spot_price < vwap:
            confirmations.append(f"Price {vwap_diff_pct:+.2f}% below VWAP")
        elif trend_15m == "bullish" and spot_price < vwap:
            conflicts.append("Price below VWAP despite bullish trend")
        elif trend_15m == "bearish" and spot_price > vwap:
            conflicts.append("Price above VWAP despite bearish trend")
    
    # Volume analysis
    volume_data = indicators_5m.get("volume", {})
    vol_signal = volume_data.get("signal", "neutral")
    vol_ratio = volume_data.get("ratio", 1.0)
    
    if vol_signal in ["high", "above_average"]:
        confirmations.append(f"Volume {vol_ratio:.1f}x average (strong participation)")
    elif vol_signal == "low":
        conflicts.append(f"Volume {vol_ratio:.1f}x average (weak participation)")
    
    # Supertrend confirmation
    st_trend = indicators_5m.get("supertrend_trend")
    if st_trend:
        if (trend_15m == "bullish" and st_trend == "bullish") or \
           (trend_15m == "bearish" and st_trend == "bearish"):
            confirmations.append(f"5M Supertrend confirms {trend_15m} trend")
        elif trend_15m != "sideways" and st_trend != trend_15m:
            conflicts.append(f"5M Supertrend {st_trend} conflicts with 15M {trend_15m}")
    
    # Determine setup type
    if len(confirmations) >= 3 and len(conflicts) <= 1:
        if trend_15m == "bullish":
            return "breakout", confirmations, conflicts
        elif trend_15m == "bearish":
            return "breakdown", confirmations, conflicts
    
    if len(conflicts) > len(confirmations):
        return "none", confirmations, conflicts
    
    return "range", confirmations, conflicts


def _analyze_option_chain(
    option_chain: list[dict[str, Any]],
    spot_price: float,
    atm_strike: float
) -> tuple[float, float, list[str], list[str]]:
    """Analyze option chain for CE/PE strength.
    
    Returns:
        Tuple of (ce_strength, pe_strength, confirmations, conflicts)
    """
    confirmations = []
    conflicts = []
    ce_strength = 0.0
    pe_strength = 0.0
    
    if not option_chain:
        return 0.0, 0.0, [], ["No option chain data"]
    
    # Analyze near-ATM strikes (ATM ± 2 strikes)
    near_atm = [
        item for item in option_chain
        if abs(item.get("strike", 0) - atm_strike) <= 200  # Adjust based on index
    ]
    
    if not near_atm:
        return 0.0, 0.0, [], ["No near-ATM options found"]
    
    # Sum OI and change OI
    total_ce_oi = sum(item.get("ce_oi", 0) or 0 for item in near_atm)
    total_pe_oi = sum(item.get("pe_oi", 0) or 0 for item in near_atm)
    total_ce_change_oi = sum(item.get("ce_change_oi", 0) or 0 for item in near_atm)
    total_pe_change_oi = sum(item.get("pe_change_oi", 0) or 0 for item in near_atm)
    total_ce_volume = sum(item.get("ce_volume", 0) or 0 for item in near_atm)
    total_pe_volume = sum(item.get("pe_volume", 0) or 0 for item in near_atm)
    
    # OI Analysis (higher PE OI = support, higher CE OI = resistance)
    total_oi = total_ce_oi + total_pe_oi
    if total_oi > 0:
        ce_oi_pct = (total_ce_oi / total_oi) * 100
        pe_oi_pct = (total_pe_oi / total_oi) * 100
        
        if pe_oi_pct > 55:
            confirmations.append(f"PE OI dominance ({pe_oi_pct:.0f}%) suggests support")
            ce_strength += 1
        elif ce_oi_pct > 55:
            confirmations.append(f"CE OI dominance ({ce_oi_pct:.0f}%) suggests resistance")
            pe_strength += 1
    
    # Change in OI Analysis
    # CE buildup (positive) = bearish (writers expecting down)
    # PE buildup (positive) = bullish (writers expecting up)
    # CE unwinding (negative) = bullish
    # PE unwinding (negative) = bearish
    
    if total_ce_change_oi > 0 and total_pe_change_oi < 0:
        confirmations.append("CE writing + PE unwinding = bearish pressure")
        pe_strength += 2
    elif total_pe_change_oi > 0 and total_ce_change_oi < 0:
        confirmations.append("PE writing + CE unwinding = bullish pressure")
        ce_strength += 2
    elif total_ce_change_oi > 0 and total_pe_change_oi > 0:
        # Both adding - check which is more
        if abs(total_ce_change_oi) > abs(total_pe_change_oi) * 1.5:
            confirmations.append("Significant CE writing = resistance building")
            pe_strength += 1
        elif abs(total_pe_change_oi) > abs(total_ce_change_oi) * 1.5:
            confirmations.append("Significant PE writing = support building")
            ce_strength += 1
        else:
            conflicts.append("Mixed OI changes in CE and PE")
    
    # Volume Analysis
    if total_ce_volume + total_pe_volume > 0:
        if total_ce_volume > total_pe_volume * 1.5:
            confirmations.append("Higher CE volume activity")
        elif total_pe_volume > total_ce_volume * 1.5:
            confirmations.append("Higher PE volume activity")
    
    # Normalize strengths
    max_strength = max(ce_strength, pe_strength, 1)
    ce_strength = (ce_strength / max_strength) * 100
    pe_strength = (pe_strength / max_strength) * 100
    
    return ce_strength, pe_strength, confirmations, conflicts


def _analyze_levels(
    spot_price: float,
    pivots: dict[str, float] | None,
    support: float,
    resistance: float
) -> list[str]:
    """Analyze price position relative to key levels."""
    notes = []
    
    if pivots:
        pivot = pivots.get("pivot", 0)
        r1 = pivots.get("r1", 0)
        s1 = pivots.get("s1", 0)
        
        if spot_price > pivot:
            if spot_price < r1:
                notes.append(f"Above pivot ({pivot:.0f}), testing R1 ({r1:.0f})")
            else:
                notes.append(f"Above R1 ({r1:.0f}) - bullish territory")
        else:
            if spot_price > s1:
                notes.append(f"Below pivot ({pivot:.0f}), testing S1 ({s1:.0f})")
            else:
                notes.append(f"Below S1 ({s1:.0f}) - bearish territory")
    
    if support and resistance:
        range_size = resistance - support
        if range_size > 0:
            position_pct = ((spot_price - support) / range_size) * 100
            if position_pct >= 80:
                notes.append(f"Near resistance zone ({resistance:.0f})")
            elif position_pct <= 20:
                notes.append(f"Near support zone ({support:.0f})")
            else:
                notes.append(f"Mid-range between S({support:.0f}) and R({resistance:.0f})")
    
    return notes


def get_market_decision(
    spot_price: float,
    candles_15m: list[dict[str, Any]],
    candles_5m: list[dict[str, Any]],
    indicators_15m: dict[str, Any],
    indicators_5m: dict[str, Any],
    option_chain: list[dict[str, Any]],
    atm_strike: float,
    support: float = 0.0,
    resistance: float = 0.0
) -> MarketDecision:
    """Generate market decision with CE/PE/WAIT signal.
    
    Args:
        spot_price: Current underlying price.
        candles_15m: 15-minute OHLCV candles.
        candles_5m: 5-minute OHLCV candles.
        indicators_15m: Calculated indicators from 15M data.
        indicators_5m: Calculated indicators from 5M data.
        option_chain: Option chain with OI, change OI, volume.
        atm_strike: ATM strike price.
        support: Support level.
        resistance: Resistance level.
        
    Returns:
        MarketDecision with signal, confidence, and analysis.
    """
    all_confirmations = []
    all_conflicts = []
    
    # 1. Analyze 15M trend
    trend_15m, trend_confirms, trend_conflicts = _analyze_trend(
        candles_15m, indicators_15m, spot_price
    )
    all_confirmations.extend(trend_confirms)
    all_conflicts.extend(trend_conflicts)
    
    # 2. Analyze 5M setup
    setup_5m, setup_confirms, setup_conflicts = _analyze_setup(
        candles_5m, indicators_5m, trend_15m, spot_price
    )
    all_confirmations.extend(setup_confirms)
    all_conflicts.extend(setup_conflicts)
    
    # 3. Analyze option chain
    ce_strength, pe_strength, oi_confirms, oi_conflicts = _analyze_option_chain(
        option_chain, spot_price, atm_strike
    )
    all_confirmations.extend(oi_confirms)
    all_conflicts.extend(oi_conflicts)
    
    # 4. Analyze levels
    pivots = indicators_5m.get("pivots") if indicators_5m else None
    level_notes = _analyze_levels(spot_price, pivots, support, resistance)
    all_confirmations.extend(level_notes)
    
    # 5. Calculate final decision
    bullish_score = 0
    bearish_score = 0
    
    # Trend contribution
    if trend_15m == "bullish":
        bullish_score += 3
    elif trend_15m == "bearish":
        bearish_score += 3
    
    # Setup contribution
    if setup_5m == "breakout":
        bullish_score += 2
    elif setup_5m == "breakdown":
        bearish_score += 2
    
    # Option chain contribution
    if ce_strength > pe_strength + 20:
        bullish_score += 2
    elif pe_strength > ce_strength + 20:
        bearish_score += 2
    
    # Indicator contributions
    if indicators_5m:
        rsi = indicators_5m.get("rsi14")
        if rsi:
            if rsi > 55:
                bullish_score += 1
            elif rsi < 45:
                bearish_score += 1
        
        st_trend = indicators_5m.get("supertrend_trend")
        if st_trend == "bullish":
            bullish_score += 1
        elif st_trend == "bearish":
            bearish_score += 1
    
    # Determine signal and confidence
    score_diff = bullish_score - bearish_score
    total_confirmations = len(all_confirmations)
    total_conflicts = len(all_conflicts)
    
    # Decision logic
    if score_diff >= 5 and total_conflicts <= 2:
        signal = MarketSignal.CE
        confidence = "High" if score_diff >= 7 else "Medium"
        summary = "🟢 CE SETUP - Multiple bullish confirmations"
        reason = f"Bullish trend with {total_confirmations} confirmations. " + \
                 f"15M trend: {trend_15m}, 5M setup: {setup_5m}."
    elif score_diff <= -5 and total_conflicts <= 2:
        signal = MarketSignal.PE
        confidence = "High" if score_diff <= -7 else "Medium"
        summary = "🔴 PE SETUP - Multiple bearish confirmations"
        reason = f"Bearish trend with {total_confirmations} confirmations. " + \
                 f"15M trend: {trend_15m}, 5M setup: {setup_5m}."
    elif abs(score_diff) >= 3 and total_conflicts <= 3:
        if score_diff > 0:
            signal = MarketSignal.CE
            confidence = "Low"
            summary = "🟢 CE SETUP (developing) - Watch for more confirmations"
        else:
            signal = MarketSignal.PE
            confidence = "Low"
            summary = "🔴 PE SETUP (developing) - Watch for more confirmations"
        reason = f"Setup developing but not fully confirmed. " + \
                 f"{total_conflicts} conflicting signals present."
    else:
        signal = MarketSignal.WAIT
        confidence = "N/A"
        summary = "🟡 WAIT - No clear setup"
        reason = f"Mixed signals: {total_conflicts} conflicts vs {total_confirmations} confirmations. " + \
                 f"15M trend: {trend_15m}, 5M setup: {setup_5m}. Avoid trading."
    
    # Get trend strength from indicators
    trend_strength = indicators_15m.get("trend_strength", "weak") if indicators_15m else "weak"
    momentum = indicators_5m.get("momentum", "neutral") if indicators_5m else "neutral"
    
    return MarketDecision(
        signal=signal,
        confidence=confidence,
        summary=summary,
        reason=reason,
        confirmations=all_confirmations,
        conflicts=all_conflicts,
        trend_15m=trend_15m,
        setup_5m=setup_5m,
        trend_strength=trend_strength,
        momentum=momentum,
        ce_strength=ce_strength,
        pe_strength=pe_strength,
    )


def analyze_market(
    market_name: str,
    spot_price: float,
    candles_15m: list[dict[str, Any]],
    candles_5m: list[dict[str, Any]],
    option_chain: list[dict[str, Any]],
    atm_strike: float,
    gift_nifty: float | None = None,
    previous_close: float | None = None,
) -> dict[str, Any]:
    """Complete market analysis with all indicators and decision.
    
    This is the main entry point for the market analysis API.
    
    Args:
        market_name: NIFTY / BANKNIFTY / SENSEX
        spot_price: Current spot price.
        candles_15m: 15-minute OHLCV candles.
        candles_5m: 5-minute OHLCV candles.
        option_chain: Option chain data.
        atm_strike: ATM strike price.
        gift_nifty: GIFT Nifty price (for opening bias).
        previous_close: Previous day close.
        
    Returns:
        Complete market analysis payload for the dashboard.
    """
    from indicators import calculate_all_indicators
    
    # Calculate indicators for both timeframes
    indicators_15m = calculate_all_indicators(candles_15m)
    indicators_5m = calculate_all_indicators(candles_5m)
    
    # Calculate support/resistance from recent price action
    if candles_5m:
        recent_lows = [c.get("low", spot_price) for c in candles_5m[-20:]]
        recent_highs = [c.get("high", spot_price) for c in candles_5m[-20:]]
        support = min(recent_lows) if recent_lows else spot_price * 0.99
        resistance = max(recent_highs) if recent_highs else spot_price * 1.01
    else:
        support = spot_price * 0.99
        resistance = spot_price * 1.01
    
    # Get market decision
    decision = get_market_decision(
        spot_price=spot_price,
        candles_15m=candles_15m,
        candles_5m=candles_5m,
        indicators_15m=indicators_15m,
        indicators_5m=indicators_5m,
        option_chain=option_chain,
        atm_strike=atm_strike,
        support=support,
        resistance=resistance,
    )
    
    # Calculate opening bias if GIFT Nifty data available
    opening_bias = "neutral"
    gap_points = 0
    if gift_nifty and previous_close:
        gap_points = gift_nifty - previous_close
        if gap_points > 50:
            opening_bias = "gap_up"
        elif gap_points < -50:
            opening_bias = "gap_down"
        else:
            opening_bias = "flat"
    
    return {
        "market_name": market_name,
        "spot_price": spot_price,
        "atm_strike": atm_strike,
        
        # Decision
        "decision": decision.to_dict(),
        
        # Indicators
        "indicators": {
            "15m": {
                "ma20": indicators_15m.get("ma20"),
                "ma50": indicators_15m.get("ma50"),
                "rsi14": indicators_15m.get("rsi14"),
                "adx14": indicators_15m.get("adx14"),
                "plus_di": indicators_15m.get("plus_di"),
                "minus_di": indicators_15m.get("minus_di"),
                "supertrend": indicators_15m.get("supertrend"),
                "supertrend_trend": indicators_15m.get("supertrend_trend"),
            },
            "5m": {
                "ma20": indicators_5m.get("ma20"),
                "ma50": indicators_5m.get("ma50"),
                "rsi14": indicators_5m.get("rsi14"),
                "adx14": indicators_5m.get("adx14"),
                "plus_di": indicators_5m.get("plus_di"),
                "minus_di": indicators_5m.get("minus_di"),
                "supertrend": indicators_5m.get("supertrend"),
                "supertrend_trend": indicators_5m.get("supertrend_trend"),
                "vwap": indicators_5m.get("vwap"),
                "volume": indicators_5m.get("volume"),
                "pivots": indicators_5m.get("pivots"),
            },
        },
        
        # Levels
        "levels": {
            "support": round(support, 2),
            "resistance": round(resistance, 2),
            "pivots": indicators_5m.get("pivots"),
        },
        
        # Opening bias
        "opening_bias": {
            "status": opening_bias,
            "gift_nifty": gift_nifty,
            "previous_close": previous_close,
            "gap_points": round(gap_points, 2) if gap_points else None,
        },
        
        # Trend summary
        "trend": {
            "direction_15m": decision.trend_15m,
            "setup_5m": decision.setup_5m,
            "strength": decision.trend_strength,
            "momentum": decision.momentum,
        },
        
        # Option strength
        "option_strength": {
            "ce": round(decision.ce_strength, 2),
            "pe": round(decision.pe_strength, 2),
        },
    }
