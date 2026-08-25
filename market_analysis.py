"""Market Analysis Module - Clean Implementation.

Provides market analysis for NIFTY/BANKNIFTY/SENSEX with:
- Technical indicators (MA, RSI, ADX, Supertrend, VWAP, Pivots)
- Support/Resistance detection
- Option chain analysis (OI, Change OI, Volume)
- CE/PE/WAIT decision engine with multiple confirmations

Main purpose: Find high-confluence setups, avoid poor setups.
"""

from __future__ import annotations

import datetime
import logging
from typing import Any

from indicators import calculate_all_indicators
from analysis import analyze_market, get_market_decision, find_support_resistance, find_oi_zones
from options import get_atm_strike, get_nearest_options, calculate_strike_gap

logger = logging.getLogger(__name__)

# IST timezone
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


def get_market_timing_status() -> dict[str, str]:
    """Return the market state and the proper IST timing message.

    Regular NSE/BSE F&O trading hours are 09:15–15:30 IST on weekdays only.
    """
    now = datetime.datetime.now(IST)
    weekday = now.weekday()
    current_time = now.time()

    if weekday >= 5:
        return {
            "status": "closed",
            "message": "Market is closed for the weekend. Regular session: 09:15–15:30 IST, Monday to Friday only.",
        }

    if current_time < datetime.time(9, 15):
        return {
            "status": "pre_market",
            "message": "Market is not open yet. Regular session starts at 09:15 IST.",
        }

    if current_time > datetime.time(15, 30):
        return {
            "status": "closed",
            "message": "Market is closed for the day. Regular session: 09:15–15:30 IST.",
        }

    return {
        "status": "open",
        "message": "Market is open. Live option data is available.",
    }


def _safe_float(value: Any, default: float = 0.0) -> float:
    """Safely convert value to float."""
    try:
        return float(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def build_market_analysis_payload(
    market_name: str,
    spot_price: float,
    candles_15m: list[dict[str, Any]],
    candles_5m: list[dict[str, Any]],
    option_chain: list[dict[str, Any]],
    gift_nifty: float | None = None,
    previous_close: float | None = None,
) -> dict[str, Any]:
    """Build complete market analysis payload for the dashboard.
    
    This is the main entry point for the /api/market-analysis endpoint.
    
    Args:
        market_name: NIFTY / BANKNIFTY / SENSEX
        spot_price: Current spot price.
        candles_15m: 15-minute OHLCV candles (oldest to newest).
        candles_5m: 5-minute OHLCV candles (oldest to newest).
        option_chain: Option chain data with OI, change OI, volume.
        gift_nifty: GIFT Nifty price (optional, for opening bias).
        previous_close: Previous day close (optional).
        
    Returns:
        Complete analysis payload for dashboard rendering.
    """
    market_timing = get_market_timing_status()
    
    # Calculate strike gap and ATM
    strike_gap = calculate_strike_gap(market_name)
    atm_strike = get_atm_strike(spot_price, strike_gap) if spot_price > 0 else 0
    
    # If market is closed, return minimal payload
    if market_timing["status"] != "open":
        return {
            "market_name": market_name,
            "market_status": market_timing["status"],
            "market_message": market_timing["message"],
            "spot_price": spot_price,
            "atm_strike": atm_strike,
            "gift_nifty": gift_nifty,
            "previous_close": previous_close,
            "decision": {
                "signal": "WAIT",
                "confidence": "N/A",
                "summary": "🟡 Market Closed",
                "reason": market_timing["message"],
                "confirmations": [],
                "conflicts": ["Market not in session"],
            },
            "indicators": {"15m": {}, "5m": {}},
            "levels": {"support": 0, "resistance": 0, "pivots": None},
            "trend": {"direction_15m": "neutral", "setup_5m": "none", "strength": "weak", "momentum": "neutral"},
            "nearest_options": {"CE": [], "PE": [], "atm_strike": atm_strike},
            "option_strength": {"ce": 0, "pe": 0},
            "oi_zones": {"ce_zones": [], "pe_zones": [], "max_pain": None},
            "refresh_interval_seconds": 60,
        }
    
    # Run full analysis using the decision engine
    try:
        analysis = analyze_market(
            market_name=market_name,
            spot_price=spot_price,
            candles_15m=candles_15m,
            candles_5m=candles_5m,
            option_chain=option_chain,
            atm_strike=atm_strike,
            gift_nifty=gift_nifty,
            previous_close=previous_close,
        )
    except Exception as exc:
        logger.exception("analyze_market failed: %s", exc)
        analysis = {}
    
    # Get nearest options
    nearest_options = get_nearest_options(option_chain, spot_price, strike_gap, count=3)
    
    # Get OI zones
    oi_zones = find_oi_zones(option_chain, spot_price, top_n=5)
    
    # Build final payload
    payload = {
        "market_name": market_name,
        "market_status": market_timing["status"],
        "market_message": market_timing["message"],
        "spot_price": spot_price,
        "atm_strike": atm_strike,
        "gift_nifty": gift_nifty,
        "previous_close": previous_close,
        
        # Decision from analysis engine
        "decision": analysis.get("decision", {
            "signal": "WAIT",
            "confidence": "Low",
            "summary": "🟡 Analysis unavailable",
            "reason": "Could not complete market analysis",
            "confirmations": [],
            "conflicts": [],
        }),
        
        # Indicators
        "indicators": analysis.get("indicators", {"15m": {}, "5m": {}}),
        
        # Price levels
        "levels": analysis.get("levels", {"support": 0, "resistance": 0, "pivots": None}),
        
        # Opening bias
        "opening_bias": analysis.get("opening_bias", {}),
        
        # Trend summary
        "trend": analysis.get("trend", {
            "direction_15m": "neutral",
            "setup_5m": "none",
            "strength": "weak",
            "momentum": "neutral",
        }),
        
        # Option analysis
        "nearest_options": nearest_options,
        "option_strength": analysis.get("option_strength", {"ce": 0, "pe": 0}),
        "oi_zones": oi_zones,
        
        # Refresh hint for frontend
        "refresh_interval_seconds": 15,
        "updated_at": datetime.datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S"),
    }
    
    return payload


def build_option_detail(
    underlying: str,
    option_type: str,
    strike: float,
    spot_price: float,
    candles: list[dict[str, Any]],
    option_chain: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build detailed analysis for a specific option.
    
    Args:
        underlying: NIFTY / BANKNIFTY / SENSEX
        option_type: CE or PE
        strike: Strike price
        spot_price: Current spot price
        candles: OHLCV candles for indicators
        option_chain: Full option chain data
        
    Returns:
        Detailed option analysis payload.
    """
    # Calculate indicators
    indicators = calculate_all_indicators(candles) if candles else {}
    
    # Find the option in chain
    option_data = None
    for item in option_chain or []:
        if _safe_float(item.get("strike")) == strike:
            option_data = item
            break
    
    if not option_data:
        option_data = {}
    
    # Build option details
    if option_type.upper() == "CE":
        ltp = _safe_float(option_data.get("ce_ltp") or option_data.get("ltp"))
        oi = _safe_float(option_data.get("ce_oi") or option_data.get("oi"))
        change_oi = _safe_float(option_data.get("ce_change_oi") or option_data.get("change_oi"))
        volume = _safe_float(option_data.get("ce_volume") or option_data.get("volume"))
        bid = option_data.get("ce_bid") or option_data.get("bid")
        ask = option_data.get("ce_ask") or option_data.get("ask")
    else:
        ltp = _safe_float(option_data.get("pe_ltp") or option_data.get("ltp"))
        oi = _safe_float(option_data.get("pe_oi") or option_data.get("oi"))
        change_oi = _safe_float(option_data.get("pe_change_oi") or option_data.get("change_oi"))
        volume = _safe_float(option_data.get("pe_volume") or option_data.get("volume"))
        bid = option_data.get("pe_bid") or option_data.get("bid")
        ask = option_data.get("pe_ask") or option_data.get("ask")
    
    # Determine trend/status
    ma20 = indicators.get("ma20") or spot_price
    ma50 = indicators.get("ma50") or spot_price
    rsi = indicators.get("rsi14") or 50
    adx = indicators.get("adx14") or 20
    supertrend_trend = indicators.get("supertrend_trend") or "neutral"
    
    if spot_price > ma20 > ma50:
        trend = "Bullish"
    elif spot_price < ma20 < ma50:
        trend = "Bearish"
    else:
        trend = "Sideways"
    
    # Status message
    if option_type.upper() == "CE":
        if trend == "Bullish" and supertrend_trend == "bullish" and rsi > 50:
            status = "🟢 CE setup confirmed - Bullish confluence"
        elif trend == "Bullish":
            status = "🟢 CE setup developing"
        elif trend == "Bearish":
            status = "⚠️ Trend against CE - Use caution"
        else:
            status = "🟡 Wait for clearer signal"
    else:
        if trend == "Bearish" and supertrend_trend == "bearish" and rsi < 50:
            status = "🔴 PE setup confirmed - Bearish confluence"
        elif trend == "Bearish":
            status = "🔴 PE setup developing"
        elif trend == "Bullish":
            status = "⚠️ Trend against PE - Use caution"
        else:
            status = "🟡 Wait for clearer signal"
    
    # Liquidity assessment
    if volume >= 10000 and oi >= 100000:
        liquidity = "Excellent"
    elif volume >= 5000 and oi >= 50000:
        liquidity = "Good"
    elif volume >= 1000 and oi >= 10000:
        liquidity = "Moderate"
    else:
        liquidity = "Low"
    
    return {
        "title": f"{underlying} {int(strike)} {option_type.upper()}",
        "underlying": underlying,
        "option_type": option_type.upper(),
        "strike": strike,
        "spot_price": spot_price,
        
        # Option data
        "option": {
            "ltp": ltp,
            "oi": oi,
            "change_oi": change_oi,
            "volume": volume,
            "bid": bid,
            "ask": ask,
            "spread": _safe_float(ask) - _safe_float(bid) if bid and ask else 0,
            "liquidity": liquidity,
        },
        
        # Technical
        "trend": trend,
        "status": status,
        "indicators": {
            "ma20": round(ma20, 2) if ma20 else None,
            "ma50": round(ma50, 2) if ma50 else None,
            "rsi14": round(rsi, 2) if rsi else None,
            "adx14": round(adx, 2) if adx else None,
            "supertrend": supertrend_trend,
        },
        
        # Support/Resistance
        "support": indicators.get("pivots", {}).get("s1") if indicators.get("pivots") else None,
        "resistance": indicators.get("pivots", {}).get("r1") if indicators.get("pivots") else None,
    }


# Legacy function for backward compatibility
def coerce_market_analysis_payload(
    market_name: str,
    spot_price: float,
    candles: list[dict[str, Any]],
    option_chain: list[dict[str, Any]],
    gift_nifty: float | None = None,
    previous_nifty_close: float | None = None,
) -> dict[str, Any]:
    """Legacy wrapper for build_market_analysis_payload.
    
    Maintains backward compatibility with existing flask_app.py calls.
    Assumes candles are 5-minute and uses same data for both timeframes.
    """
    return build_market_analysis_payload(
        market_name=market_name,
        spot_price=spot_price,
        candles_15m=candles,  # Using 5m candles for 15m analysis (not ideal but maintains compatibility)
        candles_5m=candles,
        option_chain=option_chain,
        gift_nifty=gift_nifty,
        previous_close=previous_nifty_close,
    )
