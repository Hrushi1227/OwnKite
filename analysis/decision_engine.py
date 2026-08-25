"""Decision Engine for CE/PE/WAIT market analysis.

FIVE-STEP DECISION FLOW:
========================
STEP 1: Analyze the underlying index (5M + 15M indicators)
        → Output: BULLISH / BEARISH / NEUTRAL / WAIT

STEP 2: Find nearest options (3 CE + 3 PE around ATM)
        → Dynamically calculated from live spot price

STEP 3: Check if options CONFIRM or CONTRADICT the underlying direction
        → If BULLISH: CE should confirm, PE may contradict
        → If BEARISH: PE should confirm, CE may contradict

STEP 4: Analyze each option (LTP, OI, volume, spread, liquidity)
        → Each option gets: CONFIRMS / NEUTRAL / CONTRADICTS + reason

STEP 5: Final decision combining all factors
        → BUY CE / BUY PE / WAIT + preferred contract + confidence
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional
from enum import Enum


class UnderlyingDirection(Enum):
    """Underlying market direction from Step 1."""
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    NEUTRAL = "NEUTRAL"
    WAIT = "WAIT"


class OptionConfirmation(Enum):
    """Option confirmation status from Step 3."""
    CONFIRMS = "CONFIRMS"
    NEUTRAL = "NEUTRAL"
    CONTRADICTS = "CONTRADICTS"


class FinalAction(Enum):
    """Final trading action from Step 5."""
    BUY_CE = "BUY CE"
    BUY_PE = "BUY PE"
    WAIT = "WAIT"


# Keep MarketSignal for backward compatibility
class MarketSignal(Enum):
    """Market signal types (backward compatible)."""
    CE = "CE"
    PE = "PE"
    WAIT = "WAIT"


@dataclass
class UnderlyingAnalysis:
    """Result of Step 1: Underlying index analysis."""
    direction: UnderlyingDirection
    direction_5m: str  # bullish / bearish / neutral
    direction_15m: str  # bullish / bearish / neutral
    confidence: str  # High / Medium / Low
    
    # Indicator values
    ma20_5m: Optional[float] = None
    ma50_5m: Optional[float] = None
    ma20_15m: Optional[float] = None
    ma50_15m: Optional[float] = None
    rsi_5m: Optional[float] = None
    rsi_15m: Optional[float] = None
    adx_5m: Optional[float] = None
    adx_15m: Optional[float] = None
    plus_di_5m: Optional[float] = None
    minus_di_5m: Optional[float] = None
    plus_di_15m: Optional[float] = None
    minus_di_15m: Optional[float] = None
    supertrend_5m: Optional[str] = None  # bullish / bearish
    supertrend_15m: Optional[str] = None
    vwap_5m: Optional[float] = None
    
    # Support/Resistance
    pivot: Optional[float] = None
    support_1: Optional[float] = None
    support_2: Optional[float] = None
    resistance_1: Optional[float] = None
    resistance_2: Optional[float] = None
    
    # Confirmations and conflicts
    bullish_points: list[str] = field(default_factory=list)
    bearish_points: list[str] = field(default_factory=list)
    neutral_points: list[str] = field(default_factory=list)
    
    def to_dict(self) -> dict[str, Any]:
        return {
            "direction": self.direction.value,
            "direction_5m": self.direction_5m,
            "direction_15m": self.direction_15m,
            "confidence": self.confidence,
            "indicators_5m": {
                "ma20": self.ma20_5m,
                "ma50": self.ma50_5m,
                "rsi": self.rsi_5m,
                "adx": self.adx_5m,
                "plus_di": self.plus_di_5m,
                "minus_di": self.minus_di_5m,
                "supertrend": self.supertrend_5m,
                "vwap": self.vwap_5m,
            },
            "indicators_15m": {
                "ma20": self.ma20_15m,
                "ma50": self.ma50_15m,
                "rsi": self.rsi_15m,
                "adx": self.adx_15m,
                "plus_di": self.plus_di_15m,
                "minus_di": self.minus_di_15m,
                "supertrend": self.supertrend_15m,
            },
            "support_resistance": {
                "pivot": self.pivot,
                "s1": self.support_1,
                "s2": self.support_2,
                "r1": self.resistance_1,
                "r2": self.resistance_2,
            },
            "bullish_points": self.bullish_points,
            "bearish_points": self.bearish_points,
            "neutral_points": self.neutral_points,
        }


@dataclass
class MarketDecision:
    """Final market analysis decision."""
    signal: MarketSignal
    confidence: str  # High / Medium / Low
    summary: str
    reason: str
    confirmations: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    
    # Step 1 results
    underlying_direction: str = "WAIT"  # BULLISH / BEARISH / NEUTRAL / WAIT
    direction_5m: str = "neutral"
    direction_15m: str = "neutral"
    
    # Legacy fields for backward compatibility
    trend_15m: str = "neutral"
    setup_5m: str = "none"
    trend_strength: str = "weak"
    momentum: str = "neutral"
    ce_strength: float = 0.0
    pe_strength: float = 0.0
    
    # Selected option (populated by flask_app.py)
    selected_option: dict = field(default_factory=dict)
    confidence_score: int = 0  # 0-100
    
    @property
    def action(self) -> str:
        """Return the action string: BUY CE, BUY PE, or WAIT."""
        if self.signal == MarketSignal.CE:
            return "BUY CE"
        elif self.signal == MarketSignal.PE:
            return "BUY PE"
        else:
            return "WAIT"
    
    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON response."""
        return {
            "signal": self.signal.value,
            "action": self.action,
            "confidence": self.confidence,
            "confidence_score": self.confidence_score,
            "summary": self.summary,
            "reason": self.reason,
            "confirmations": self.confirmations,
            "conflicts": self.conflicts,
            # Step 1 results
            "underlying_direction": self.underlying_direction,
            "direction_5m": self.direction_5m,
            "direction_15m": self.direction_15m,
            # Legacy fields
            "trend_15m": self.trend_15m,
            "setup_5m": self.setup_5m,
            "trend_strength": self.trend_strength,
            "momentum": self.momentum,
            "ce_strength": round(self.ce_strength, 2),
            "pe_strength": round(self.pe_strength, 2),
            "selected_option": self.selected_option,
        }


# ===========================================================================
# STEP 1: ANALYZE THE UNDERLYING INDEX
# ===========================================================================


def analyze_underlying_direction(
    spot_price: float,
    indicators_5m: dict[str, Any],
    indicators_15m: dict[str, Any],
    pivots: dict[str, Any] | None = None,
) -> tuple[str, str, str, list[str], list[str]]:
    """
    STEP 1: Analyze the underlying index to determine market direction.
    
    This is the FIRST and MOST IMPORTANT step.
    Do NOT analyze options yet - only the underlying index.
    
    Args:
        spot_price: Current index price (NIFTY/BANKNIFTY/SENSEX)
        indicators_5m: 5-minute timeframe indicators
        indicators_15m: 15-minute timeframe indicators
        pivots: Pivot points (optional)
    
    Returns:
        Tuple of (direction, direction_5m, direction_15m, bullish_points, bearish_points)
        direction: BULLISH / BEARISH / NEUTRAL / WAIT
    """
    bullish_points = []
    bearish_points = []
    bullish_score = 0
    bearish_score = 0
    
    # Check if we have minimum required data
    if not indicators_5m and not indicators_15m:
        return "WAIT", "unknown", "unknown", [], ["No indicator data available"]
    
    # ----- 15-MINUTE TIMEFRAME ANALYSIS (Primary trend) -----
    direction_15m = "neutral"
    
    if indicators_15m and not indicators_15m.get("error"):
        # MA20/MA50 Analysis
        ma20_15m = indicators_15m.get("ma20")
        ma50_15m = indicators_15m.get("ma50")
        
        if ma20_15m and ma50_15m and spot_price:
            if spot_price > ma20_15m > ma50_15m:
                bullish_points.append("15M: Price > MA20 > MA50 (bullish structure)")
                bullish_score += 3
            elif spot_price < ma20_15m < ma50_15m:
                bearish_points.append("15M: Price < MA20 < MA50 (bearish structure)")
                bearish_score += 3
            elif spot_price > ma20_15m:
                bullish_points.append("15M: Price above MA20")
                bullish_score += 1
            elif spot_price < ma20_15m:
                bearish_points.append("15M: Price below MA20")
                bearish_score += 1
        
        # RSI Analysis
        rsi_15m = indicators_15m.get("rsi")
        if rsi_15m is not None:
            if rsi_15m >= 60:
                bullish_points.append(f"15M: RSI={rsi_15m:.0f} (bullish momentum)")
                bullish_score += 2
            elif rsi_15m <= 40:
                bearish_points.append(f"15M: RSI={rsi_15m:.0f} (bearish momentum)")
                bearish_score += 2
        
        # ADX + DI Analysis
        adx_15m = indicators_15m.get("adx")
        plus_di_15m = indicators_15m.get("plus_di")
        minus_di_15m = indicators_15m.get("minus_di")
        
        if adx_15m is not None and plus_di_15m is not None and minus_di_15m is not None:
            if adx_15m >= 25:  # Strong trend
                if plus_di_15m > minus_di_15m:
                    bullish_points.append(f"15M: ADX={adx_15m:.0f}, +DI > -DI (strong bullish trend)")
                    bullish_score += 3
                else:
                    bearish_points.append(f"15M: ADX={adx_15m:.0f}, -DI > +DI (strong bearish trend)")
                    bearish_score += 3
            elif adx_15m >= 20:  # Moderate trend
                if plus_di_15m > minus_di_15m:
                    bullish_points.append(f"15M: ADX={adx_15m:.0f}, +DI > -DI (moderate bullish)")
                    bullish_score += 1
                else:
                    bearish_points.append(f"15M: ADX={adx_15m:.0f}, -DI > +DI (moderate bearish)")
                    bearish_score += 1
        
        # Supertrend Analysis
        supertrend_15m = indicators_15m.get("supertrend_signal")
        if supertrend_15m:
            if supertrend_15m.lower() == "buy":
                bullish_points.append("15M: Supertrend BUY signal")
                bullish_score += 2
            elif supertrend_15m.lower() == "sell":
                bearish_points.append("15M: Supertrend SELL signal")
                bearish_score += 2
        
        # Determine 15M direction
        diff_15m = bullish_score - bearish_score
        if diff_15m >= 4:
            direction_15m = "bullish"
        elif diff_15m <= -4:
            direction_15m = "bearish"
        else:
            direction_15m = "neutral"
    
    # ----- 5-MINUTE TIMEFRAME ANALYSIS (Confirmation/Setup) -----
    direction_5m = "neutral"
    score_5m_bullish = 0
    score_5m_bearish = 0
    
    if indicators_5m and not indicators_5m.get("error"):
        # MA20/MA50 Analysis
        ma20_5m = indicators_5m.get("ma20")
        ma50_5m = indicators_5m.get("ma50")
        
        if ma20_5m and ma50_5m and spot_price:
            if spot_price > ma20_5m > ma50_5m:
                bullish_points.append("5M: Price > MA20 > MA50 (bullish confirmation)")
                score_5m_bullish += 2
            elif spot_price < ma20_5m < ma50_5m:
                bearish_points.append("5M: Price < MA20 < MA50 (bearish confirmation)")
                score_5m_bearish += 2
        
        # RSI Analysis
        rsi_5m = indicators_5m.get("rsi")
        if rsi_5m is not None:
            if rsi_5m >= 55:
                bullish_points.append(f"5M: RSI={rsi_5m:.0f} (bullish)")
                score_5m_bullish += 1
            elif rsi_5m <= 45:
                bearish_points.append(f"5M: RSI={rsi_5m:.0f} (bearish)")
                score_5m_bearish += 1
        
        # ADX + DI Analysis
        adx_5m = indicators_5m.get("adx")
        plus_di_5m = indicators_5m.get("plus_di")
        minus_di_5m = indicators_5m.get("minus_di")
        
        if adx_5m is not None and plus_di_5m is not None and minus_di_5m is not None:
            if adx_5m >= 20:
                if plus_di_5m > minus_di_5m:
                    bullish_points.append(f"5M: +DI > -DI (bullish momentum)")
                    score_5m_bullish += 1
                else:
                    bearish_points.append(f"5M: -DI > +DI (bearish momentum)")
                    score_5m_bearish += 1
        
        # Supertrend Analysis
        supertrend_5m = indicators_5m.get("supertrend_signal")
        if supertrend_5m:
            if supertrend_5m.lower() == "buy":
                bullish_points.append("5M: Supertrend BUY")
                score_5m_bullish += 2
            elif supertrend_5m.lower() == "sell":
                bearish_points.append("5M: Supertrend SELL")
                score_5m_bearish += 2
        
        # VWAP Analysis (only when available)
        vwap_5m = indicators_5m.get("vwap")
        if vwap_5m and spot_price:
            if spot_price > vwap_5m:
                bullish_points.append(f"5M: Price above VWAP ({vwap_5m:.0f})")
                score_5m_bullish += 1
            elif spot_price < vwap_5m:
                bearish_points.append(f"5M: Price below VWAP ({vwap_5m:.0f})")
                score_5m_bearish += 1
        
        # Determine 5M direction
        diff_5m = score_5m_bullish - score_5m_bearish
        if diff_5m >= 3:
            direction_5m = "bullish"
        elif diff_5m <= -3:
            direction_5m = "bearish"
        else:
            direction_5m = "neutral"
    
    # Add 5M scores to total
    bullish_score += score_5m_bullish
    bearish_score += score_5m_bearish
    
    # ----- PIVOT / SUPPORT-RESISTANCE ANALYSIS -----
    if pivots:
        pivot = pivots.get("pivot")
        r1 = pivots.get("r1")
        s1 = pivots.get("s1")
        
        if pivot and spot_price:
            if spot_price > pivot:
                bullish_points.append(f"Above pivot ({pivot:.0f})")
                bullish_score += 1
                if r1 and spot_price > r1:
                    bullish_points.append(f"Above R1 ({r1:.0f}) - bullish territory")
                    bullish_score += 1
            else:
                bearish_points.append(f"Below pivot ({pivot:.0f})")
                bearish_score += 1
                if s1 and spot_price < s1:
                    bearish_points.append(f"Below S1 ({s1:.0f}) - bearish territory")
                    bearish_score += 1
    
    # ----- FINAL DIRECTION DETERMINATION -----
    total_diff = bullish_score - bearish_score
    
    # Both timeframes should agree for a strong signal
    if direction_15m == "bullish" and direction_5m == "bullish" and total_diff >= 6:
        direction = "BULLISH"
    elif direction_15m == "bearish" and direction_5m == "bearish" and total_diff <= -6:
        direction = "BEARISH"
    elif direction_15m == "bullish" and total_diff >= 4:
        direction = "BULLISH"
    elif direction_15m == "bearish" and total_diff <= -4:
        direction = "BEARISH"
    elif abs(total_diff) <= 2:
        direction = "NEUTRAL"
    elif direction_15m != direction_5m and direction_15m != "neutral" and direction_5m != "neutral":
        # Conflicting signals between timeframes
        direction = "WAIT"
    else:
        direction = "NEUTRAL"
    
    return direction, direction_5m, direction_15m, bullish_points, bearish_points


# ===========================================================================
# STEP 3: CHECK IF OPTIONS CONFIRM THE UNDERLYING
# ===========================================================================


def analyze_option_confirmation(
    option: dict[str, Any],
    underlying_direction: str,
    atm_strike: float,
) -> tuple[str, str]:
    """
    STEP 3: Check if a single option CONFIRMS or CONTRADICTS the underlying.
    
    Args:
        option: Option data (strike, ltp, oi, volume, etc.)
        underlying_direction: BULLISH / BEARISH / NEUTRAL / WAIT
        atm_strike: Current ATM strike
    
    Returns:
        Tuple of (confirmation_status, reason)
        confirmation_status: CONFIRMS / NEUTRAL / CONTRADICTS
    """
    opt_type = option.get("option_type", "").upper()
    strike = option.get("strike", 0)
    ltp = option.get("ltp")
    oi = option.get("oi")
    change_oi = option.get("change_oi")
    volume = option.get("volume")
    liquidity_score = option.get("liquidity_score", 0)
    spread = option.get("spread")
    
    reasons = []
    confirm_score = 0
    
    # Check liquidity first - if poor, can't trade
    if liquidity_score is not None:
        if liquidity_score >= 7:
            reasons.append("Excellent liquidity")
            confirm_score += 2
        elif liquidity_score >= 5:
            reasons.append("Good liquidity")
            confirm_score += 1
        elif liquidity_score >= 3:
            reasons.append("Moderate liquidity")
        else:
            reasons.append("Poor liquidity")
            confirm_score -= 2
    
    # Check OI (high OI = more interest)
    if oi is not None:
        if oi >= 500000:
            reasons.append("High OI")
            confirm_score += 1
        elif oi >= 100000:
            reasons.append("Decent OI")
        elif oi > 0:
            reasons.append("Low OI")
            confirm_score -= 1
    
    # Check Volume (high volume = activity)
    if volume is not None:
        if volume >= 100000:
            reasons.append("High volume")
            confirm_score += 1
        elif volume >= 10000:
            reasons.append("Moderate volume")
        elif volume > 0:
            reasons.append("Low volume")
    
    # Check Change in OI
    if change_oi is not None:
        if opt_type == "CE":
            # For CE: if underlying is bullish, unwinding (negative change) is good
            # Writing (positive change) means resistance
            if underlying_direction == "BULLISH":
                if change_oi < 0:
                    reasons.append("CE unwinding (bullish)")
                    confirm_score += 1
                elif change_oi > 50000:
                    reasons.append("Heavy CE writing (resistance)")
                    confirm_score -= 1
        elif opt_type == "PE":
            # For PE: if underlying is bearish, unwinding is good
            # Writing means support
            if underlying_direction == "BEARISH":
                if change_oi < 0:
                    reasons.append("PE unwinding (bearish)")
                    confirm_score += 1
                elif change_oi > 50000:
                    reasons.append("Heavy PE writing (support)")
                    confirm_score -= 1
    
    # Check spread (tighter is better)
    if spread is not None:
        if spread <= 2:
            reasons.append("Tight spread")
            confirm_score += 1
        elif spread >= 10:
            reasons.append("Wide spread")
            confirm_score -= 1
    
    # Check ATM proximity
    if atm_strike and strike:
        if strike == atm_strike:
            reasons.append("ATM strike")
            confirm_score += 1
    
    # Determine confirmation based on underlying direction and option type
    if underlying_direction == "BULLISH":
        if opt_type == "CE":
            # CE should confirm bullish
            if confirm_score >= 3:
                status = "CONFIRMS"
            elif confirm_score >= 1:
                status = "NEUTRAL"
            else:
                status = "CONTRADICTS"
        else:  # PE
            # PE contradicts bullish (unless unwinding)
            if confirm_score >= 2:
                status = "NEUTRAL"
            else:
                status = "CONTRADICTS"
    
    elif underlying_direction == "BEARISH":
        if opt_type == "PE":
            # PE should confirm bearish
            if confirm_score >= 3:
                status = "CONFIRMS"
            elif confirm_score >= 1:
                status = "NEUTRAL"
            else:
                status = "CONTRADICTS"
        else:  # CE
            # CE contradicts bearish
            if confirm_score >= 2:
                status = "NEUTRAL"
            else:
                status = "CONTRADICTS"
    
    else:  # NEUTRAL or WAIT
        status = "NEUTRAL"
        reasons.append("Underlying direction unclear")
    
    reason_str = ", ".join(reasons) if reasons else "No specific factors"
    return status, reason_str


# ===========================================================================
# STEP 4 & 5: FINAL DECISION
# ===========================================================================


def get_market_decision(
    spot_price: float,
    candles_15m: list[dict[str, Any]],
    candles_5m: list[dict[str, Any]],
    indicators_15m: dict[str, Any],
    indicators_5m: dict[str, Any],
    option_chain: list[dict[str, Any]],
    atm_strike: float,
    support: float = 0.0,
    resistance: float = 0.0,
    pivots: dict[str, Any] | None = None,
) -> MarketDecision:
    """
    Generate market decision using the 5-STEP FLOW.
    
    STEP 1: Analyze underlying index (5M + 15M) → BULLISH/BEARISH/NEUTRAL/WAIT
    STEP 2: Find nearest options (already done by caller)
    STEP 3: Check if options confirm the underlying direction
    STEP 4: Analyze each option
    STEP 5: Final decision (BUY CE / BUY PE / WAIT)
    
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
        pivots: Pivot points dict.
        
    Returns:
        MarketDecision with signal, confidence, and analysis.
    """
    all_confirmations = []
    all_conflicts = []
    
    # =========================================================================
    # STEP 1: ANALYZE THE UNDERLYING INDEX FIRST
    # =========================================================================
    # This is the FIRST and MOST IMPORTANT step.
    # Do NOT analyze options yet - only the underlying index.
    
    underlying_direction, direction_5m, direction_15m, bullish_points, bearish_points = \
        analyze_underlying_direction(
            spot_price=spot_price,
            indicators_5m=indicators_5m,
            indicators_15m=indicators_15m,
            pivots=pivots,
        )
    
    # Add analysis points to confirmations/conflicts
    all_confirmations.extend(bullish_points)
    all_confirmations.extend(bearish_points)
    
    # =========================================================================
    # STEP 3 & 4: ANALYZE OPTIONS (if underlying has clear direction)
    # =========================================================================
    # Only analyze options AFTER we know the underlying direction.
    
    ce_strength = 0.0
    pe_strength = 0.0
    ce_confirming = 0
    pe_confirming = 0
    
    if option_chain and underlying_direction in ("BULLISH", "BEARISH"):
        # Analyze option chain for confirmation
        for opt in option_chain:
            opt_type = opt.get("instrument_type", "").upper()
            
            # Get confirmation status
            status, reason = analyze_option_confirmation(opt, underlying_direction, atm_strike)
            
            if opt_type == "CE":
                if status == "CONFIRMS":
                    ce_confirming += 1
                    ce_strength += 1
                    all_confirmations.append(f"CE {opt.get('strike')} confirms: {reason}")
                elif status == "CONTRADICTS":
                    all_conflicts.append(f"CE {opt.get('strike')} contradicts: {reason}")
            elif opt_type == "PE":
                if status == "CONFIRMS":
                    pe_confirming += 1
                    pe_strength += 1
                    all_confirmations.append(f"PE {opt.get('strike')} confirms: {reason}")
                elif status == "CONTRADICTS":
                    all_conflicts.append(f"PE {opt.get('strike')} contradicts: {reason}")
        
        # Normalize strengths
        ce_strength = min(100, ce_strength * 25)
        pe_strength = min(100, pe_strength * 25)
    
    # =========================================================================
    # STEP 5: FINAL DECISION
    # =========================================================================
    # Combine underlying direction + option confirmation + conflicts
    
    total_confirmations = len(all_confirmations)
    total_conflicts = len(all_conflicts)
    
    # Decision logic based on underlying direction
    if underlying_direction == "BULLISH":
        # Underlying is bullish - check if CE confirms
        if ce_confirming >= 2 and total_conflicts <= 2:
            signal = MarketSignal.CE
            confidence = "High" if ce_confirming >= 3 else "Medium"
            summary = "🟢 BUY CE - Bullish underlying with CE confirmation"
            reason = f"Underlying is BULLISH (5M: {direction_5m}, 15M: {direction_15m}). " + \
                     f"{ce_confirming} CE options confirm the move."
        elif ce_confirming >= 1 and total_conflicts <= 3:
            signal = MarketSignal.CE
            confidence = "Low"
            summary = "🟢 BUY CE (developing) - Bullish but weak CE confirmation"
            reason = f"Underlying is BULLISH but only {ce_confirming} CE options confirm. " + \
                     f"Watch for stronger confirmation."
        else:
            # Underlying bullish but CE doesn't confirm - WAIT
            signal = MarketSignal.WAIT
            confidence = "N/A"
            summary = "🟡 WAIT - Bullish underlying but CE options do not confirm"
            reason = f"Underlying is BULLISH but CE options not confirming. " + \
                     f"Do not force the trade."
            all_conflicts.append("CE options not confirming bullish move")
    
    elif underlying_direction == "BEARISH":
        # Underlying is bearish - check if PE confirms
        if pe_confirming >= 2 and total_conflicts <= 2:
            signal = MarketSignal.PE
            confidence = "High" if pe_confirming >= 3 else "Medium"
            summary = "🔴 BUY PE - Bearish underlying with PE confirmation"
            reason = f"Underlying is BEARISH (5M: {direction_5m}, 15M: {direction_15m}). " + \
                     f"{pe_confirming} PE options confirm the move."
        elif pe_confirming >= 1 and total_conflicts <= 3:
            signal = MarketSignal.PE
            confidence = "Low"
            summary = "🔴 BUY PE (developing) - Bearish but weak PE confirmation"
            reason = f"Underlying is BEARISH but only {pe_confirming} PE options confirm. " + \
                     f"Watch for stronger confirmation."
        else:
            # Underlying bearish but PE doesn't confirm - WAIT
            signal = MarketSignal.WAIT
            confidence = "N/A"
            summary = "🟡 WAIT - Bearish underlying but PE options do not confirm"
            reason = f"Underlying is BEARISH but PE options not confirming. " + \
                     f"Do not force the trade."
            all_conflicts.append("PE options not confirming bearish move")
    
    elif underlying_direction == "NEUTRAL":
        signal = MarketSignal.WAIT
        confidence = "N/A"
        summary = "🟡 WAIT - Underlying direction is NEUTRAL"
        reason = f"No clear trend in underlying. 5M: {direction_5m}, 15M: {direction_15m}. " + \
                 f"Avoid trading until direction is clear."
    
    else:  # WAIT or conflicting
        signal = MarketSignal.WAIT
        confidence = "N/A"
        summary = "🟡 WAIT - Conflicting signals or insufficient data"
        reason = f"Cannot determine clear direction. " + \
                 f"5M: {direction_5m}, 15M: {direction_15m}. Wait for clarity."
    
    return MarketDecision(
        signal=signal,
        confidence=confidence,
        summary=summary,
        reason=reason,
        confirmations=all_confirmations,
        conflicts=all_conflicts,
        # Step 1 results
        underlying_direction=underlying_direction,
        direction_5m=direction_5m,
        direction_15m=direction_15m,
        # Legacy fields
        trend_15m=direction_15m,
        setup_5m=direction_5m,
        trend_strength="strong" if confidence == "High" else "moderate" if confidence == "Medium" else "weak",
        momentum=direction_5m,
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
