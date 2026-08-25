"""Support/Resistance and OI zone detection."""

from __future__ import annotations

from typing import Any


def find_support_resistance(
    candles: list[dict[str, Any]],
    lookback: int = 20
) -> dict[str, float]:
    """Find support and resistance from recent price action.
    
    Args:
        candles: OHLCV candles.
        lookback: Number of candles to analyze.
        
    Returns:
        Dict with support, resistance, and key levels.
    """
    if not candles:
        return {"support": 0, "resistance": 0, "levels": []}
    
    recent = candles[-lookback:]
    
    lows = [c.get("low", 0) for c in recent]
    highs = [c.get("high", 0) for c in recent]
    closes = [c.get("close", 0) for c in recent]
    
    support = min(lows) if lows else 0
    resistance = max(highs) if highs else 0
    
    # Find swing highs and lows
    levels = []
    for i in range(2, len(recent) - 2):
        # Swing high
        if highs[i] > highs[i-1] and highs[i] > highs[i-2] and \
           highs[i] > highs[i+1] and highs[i] > highs[i+2]:
            levels.append({"type": "resistance", "price": highs[i]})
        
        # Swing low
        if lows[i] < lows[i-1] and lows[i] < lows[i-2] and \
           lows[i] < lows[i+1] and lows[i] < lows[i+2]:
            levels.append({"type": "support", "price": lows[i]})
    
    # Sort and dedupe levels
    levels = sorted(levels, key=lambda x: x["price"])
    
    return {
        "support": round(support, 2),
        "resistance": round(resistance, 2),
        "levels": levels,
    }


def find_oi_zones(
    option_chain: list[dict[str, Any]],
    spot_price: float,
    top_n: int = 5
) -> dict[str, Any]:
    """Find high OI zones from option chain.
    
    These represent potential support/resistance from options market.
    
    Args:
        option_chain: Option chain data with OI.
        spot_price: Current spot price.
        top_n: Number of top OI strikes to return.
        
    Returns:
        Dict with high OI CE strikes (resistance) and PE strikes (support).
    """
    if not option_chain:
        return {
            "ce_zones": [],
            "pe_zones": [],
            "max_pain": None,
        }
    
    # Sort by OI
    ce_by_oi = sorted(
        option_chain,
        key=lambda x: x.get("ce_oi", 0) or 0,
        reverse=True
    )[:top_n]
    
    pe_by_oi = sorted(
        option_chain,
        key=lambda x: x.get("pe_oi", 0) or 0,
        reverse=True
    )[:top_n]
    
    ce_zones = [
        {
            "strike": item.get("strike"),
            "oi": item.get("ce_oi", 0),
            "change_oi": item.get("ce_change_oi", 0),
            "distance": item.get("strike", 0) - spot_price,
        }
        for item in ce_by_oi if item.get("strike", 0) > spot_price
    ]
    
    pe_zones = [
        {
            "strike": item.get("strike"),
            "oi": item.get("pe_oi", 0),
            "change_oi": item.get("pe_change_oi", 0),
            "distance": spot_price - item.get("strike", 0),
        }
        for item in pe_by_oi if item.get("strike", 0) < spot_price
    ]
    
    # Calculate max pain (simplified - strike with highest combined OI)
    max_pain_strike = None
    max_combined_oi = 0
    
    for item in option_chain:
        combined = (item.get("ce_oi", 0) or 0) + (item.get("pe_oi", 0) or 0)
        if combined > max_combined_oi:
            max_combined_oi = combined
            max_pain_strike = item.get("strike")
    
    return {
        "ce_zones": ce_zones,
        "pe_zones": pe_zones,
        "max_pain": max_pain_strike,
    }
