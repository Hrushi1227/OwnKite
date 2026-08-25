"""Technical indicators for market analysis.

Implements:
- MA20, MA50 (Simple Moving Averages)
- Supertrend (10, 3)
- RSI (14)
- ADX (14) with +DI, -DI
- VWAP (Volume Weighted Average Price)
- Pivot Points (Standard)
"""

from __future__ import annotations

from typing import Any, Optional
import math


def _safe_float(value: Any, default: float = 0.0) -> float:
    """Safely convert value to float."""
    try:
        return float(value) if value is not None else default
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Moving Averages
# ---------------------------------------------------------------------------


def calculate_ma(prices: list[float], period: int) -> Optional[float]:
    """Calculate Simple Moving Average.
    
    Args:
        prices: List of closing prices (oldest to newest).
        period: MA period (e.g., 20, 50).
        
    Returns:
        MA value or None if insufficient data.
    """
    if not prices or len(prices) < period:
        return None
    return sum(prices[-period:]) / period


def calculate_ema(prices: list[float], period: int) -> Optional[float]:
    """Calculate Exponential Moving Average.
    
    Args:
        prices: List of closing prices (oldest to newest).
        period: EMA period.
        
    Returns:
        EMA value or None if insufficient data.
    """
    if not prices or len(prices) < period:
        return None
    
    multiplier = 2 / (period + 1)
    ema = sum(prices[:period]) / period  # Start with SMA
    
    for price in prices[period:]:
        ema = (price - ema) * multiplier + ema
    
    return ema


# ---------------------------------------------------------------------------
# RSI (Relative Strength Index)
# ---------------------------------------------------------------------------


def calculate_rsi(prices: list[float], period: int = 14) -> Optional[float]:
    """Calculate RSI using Wilder's smoothing method.
    
    Args:
        prices: List of closing prices (oldest to newest).
        period: RSI period (default 14).
        
    Returns:
        RSI value (0-100) or None if insufficient data.
    """
    if not prices or len(prices) < period + 1:
        return None
    
    gains = []
    losses = []
    
    for i in range(1, len(prices)):
        change = prices[i] - prices[i - 1]
        gains.append(max(change, 0))
        losses.append(max(-change, 0))
    
    if len(gains) < period:
        return None
    
    # Initial average using SMA
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    
    # Wilder's smoothing for subsequent values
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    
    if avg_loss == 0:
        return 100.0
    
    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    
    return round(rsi, 2)


# ---------------------------------------------------------------------------
# ADX (Average Directional Index) with +DI, -DI
# ---------------------------------------------------------------------------


def calculate_adx(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    period: int = 14
) -> dict[str, Optional[float]]:
    """Calculate ADX, +DI, and -DI.
    
    Args:
        highs: List of high prices.
        lows: List of low prices.
        closes: List of closing prices.
        period: ADX period (default 14).
        
    Returns:
        Dict with 'adx', 'plus_di', 'minus_di' values.
    """
    result = {"adx": None, "plus_di": None, "minus_di": None}
    
    if not all([highs, lows, closes]) or len(highs) < period + 1:
        return result
    
    n = len(highs)
    if n != len(lows) or n != len(closes):
        return result
    
    # Calculate True Range, +DM, -DM
    tr_list = []
    plus_dm_list = []
    minus_dm_list = []
    
    for i in range(1, n):
        high = highs[i]
        low = lows[i]
        prev_high = highs[i - 1]
        prev_low = lows[i - 1]
        prev_close = closes[i - 1]
        
        # True Range
        tr = max(
            high - low,
            abs(high - prev_close),
            abs(low - prev_close)
        )
        tr_list.append(tr)
        
        # Directional Movement
        up_move = high - prev_high
        down_move = prev_low - low
        
        plus_dm = up_move if up_move > down_move and up_move > 0 else 0
        minus_dm = down_move if down_move > up_move and down_move > 0 else 0
        
        plus_dm_list.append(plus_dm)
        minus_dm_list.append(minus_dm)
    
    if len(tr_list) < period:
        return result
    
    # Wilder's smoothing: first value is SMA, then exponential decay
    # Returns AVERAGES not sums
    def wilder_smooth(values: list[float], period: int) -> list[float]:
        if len(values) < period:
            return []
        # First smoothed value is SMA
        first_avg = sum(values[:period]) / period
        smoothed = [first_avg]
        # Subsequent values use Wilder's smoothing: prev * (n-1)/n + current/n
        for i in range(period, len(values)):
            new_val = smoothed[-1] * (period - 1) / period + values[i] / period
            smoothed.append(new_val)
        return smoothed
    
    atr_list = wilder_smooth(tr_list, period)
    plus_dm_smooth = wilder_smooth(plus_dm_list, period)
    minus_dm_smooth = wilder_smooth(minus_dm_list, period)
    
    if not atr_list:
        return result
    
    # Calculate +DI, -DI
    plus_di_list = []
    minus_di_list = []
    dx_list = []
    
    for i in range(len(atr_list)):
        atr = atr_list[i]
        if atr == 0:
            plus_di_list.append(0)
            minus_di_list.append(0)
            dx_list.append(0)
            continue
        
        # +DI = 100 * smoothed(+DM) / smoothed(ATR)
        plus_di = 100 * plus_dm_smooth[i] / atr
        minus_di = 100 * minus_dm_smooth[i] / atr
        
        # Clamp DI to 0-100 range
        plus_di = max(0, min(100, plus_di))
        minus_di = max(0, min(100, minus_di))
        
        plus_di_list.append(plus_di)
        minus_di_list.append(minus_di)
        
        # DX = 100 * |+DI - -DI| / (+DI + -DI)
        di_sum = plus_di + minus_di
        if di_sum == 0:
            dx_list.append(0)
        else:
            dx = 100 * abs(plus_di - minus_di) / di_sum
            dx_list.append(dx)
    
    if len(dx_list) < period:
        return result
    
    # ADX is Wilder-smoothed DX (also returns averages 0-100)
    adx_list = wilder_smooth(dx_list, period)
    
    if adx_list:
        adx_val = adx_list[-1]
        # ADX should always be 0-100
        adx_val = max(0, min(100, adx_val))
        result["adx"] = round(adx_val, 2)
        result["plus_di"] = round(plus_di_list[-1], 2)
        result["minus_di"] = round(minus_di_list[-1], 2)
    
    return result


# ---------------------------------------------------------------------------
# Supertrend
# ---------------------------------------------------------------------------


def calculate_supertrend(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    period: int = 10,
    multiplier: float = 3.0
) -> dict[str, Any]:
    """Calculate Supertrend indicator.
    
    Args:
        highs: List of high prices.
        lows: List of low prices.
        closes: List of closing prices.
        period: ATR period (default 10).
        multiplier: ATR multiplier (default 3.0).
        
    Returns:
        Dict with 'value', 'trend' ('bullish'/'bearish'), 'upper_band', 'lower_band'.
    """
    result = {
        "value": None,
        "trend": None,
        "upper_band": None,
        "lower_band": None
    }
    
    if not all([highs, lows, closes]) or len(highs) < period + 1:
        return result
    
    n = len(highs)
    if n != len(lows) or n != len(closes):
        return result
    
    # Calculate ATR
    tr_list = []
    for i in range(1, n):
        high = highs[i]
        low = lows[i]
        prev_close = closes[i - 1]
        
        tr = max(
            high - low,
            abs(high - prev_close),
            abs(low - prev_close)
        )
        tr_list.append(tr)
    
    if len(tr_list) < period:
        return result
    
    # Calculate ATR using SMA initially, then Wilder's smoothing
    atr = sum(tr_list[:period]) / period
    atr_values = [atr]
    
    for i in range(period, len(tr_list)):
        atr = (atr * (period - 1) + tr_list[i]) / period
        atr_values.append(atr)
    
    # Calculate Supertrend
    supertrend = []
    trend = []
    upper_bands = []
    lower_bands = []
    
    for i in range(len(atr_values)):
        idx = i + period  # Offset for closes
        if idx >= n:
            break
            
        hl2 = (highs[idx] + lows[idx]) / 2
        atr_val = atr_values[i]
        
        upper_band = hl2 + multiplier * atr_val
        lower_band = hl2 - multiplier * atr_val
        
        if i == 0:
            # First value
            supertrend.append(lower_band if closes[idx] > upper_band else upper_band)
            trend.append("bullish" if closes[idx] > upper_band else "bearish")
        else:
            prev_supertrend = supertrend[-1]
            prev_trend = trend[-1]
            prev_close = closes[idx - 1]
            curr_close = closes[idx]
            
            # Adjust bands based on previous values
            if prev_trend == "bullish":
                lower_band = max(lower_band, upper_bands[-1] if len(upper_bands) > 0 and trend[-1] == "bearish" else lower_band)
            else:
                upper_band = min(upper_band, lower_bands[-1] if len(lower_bands) > 0 and trend[-1] == "bullish" else upper_band)
            
            # Determine trend
            if prev_trend == "bullish":
                if curr_close < prev_supertrend:
                    trend.append("bearish")
                    supertrend.append(upper_band)
                else:
                    trend.append("bullish")
                    supertrend.append(max(lower_band, prev_supertrend))
            else:
                if curr_close > prev_supertrend:
                    trend.append("bullish")
                    supertrend.append(lower_band)
                else:
                    trend.append("bearish")
                    supertrend.append(min(upper_band, prev_supertrend))
        
        upper_bands.append(upper_band)
        lower_bands.append(lower_band)
    
    if supertrend:
        result["value"] = round(supertrend[-1], 2)
        result["trend"] = trend[-1]
        result["upper_band"] = round(upper_bands[-1], 2)
        result["lower_band"] = round(lower_bands[-1], 2)
    
    return result


# ---------------------------------------------------------------------------
# VWAP (Volume Weighted Average Price)
# ---------------------------------------------------------------------------


def calculate_vwap(
    highs: list[float],
    lows: list[float],
    closes: list[float],
    volumes: list[float]
) -> Optional[float]:
    """Calculate VWAP for the given data.
    
    Args:
        highs: List of high prices.
        lows: List of low prices.
        closes: List of closing prices.
        volumes: List of volumes.
        
    Returns:
        VWAP value or None if insufficient data.
    """
    if not all([highs, lows, closes, volumes]):
        return None
    
    n = len(highs)
    if n != len(lows) or n != len(closes) or n != len(volumes):
        return None
    
    if n == 0:
        return None
    
    # Typical price = (High + Low + Close) / 3
    cumulative_tp_volume = 0.0
    cumulative_volume = 0.0
    
    for i in range(n):
        typical_price = (highs[i] + lows[i] + closes[i]) / 3
        volume = volumes[i]
        
        cumulative_tp_volume += typical_price * volume
        cumulative_volume += volume
    
    if cumulative_volume == 0:
        return None
    
    return round(cumulative_tp_volume / cumulative_volume, 2)


# ---------------------------------------------------------------------------
# Pivot Points (Standard/Classic)
# ---------------------------------------------------------------------------


def calculate_pivots(
    high: float,
    low: float,
    close: float
) -> dict[str, float]:
    """Calculate Standard Pivot Points.
    
    Args:
        high: Previous day/session high.
        low: Previous day/session low.
        close: Previous day/session close.
        
    Returns:
        Dict with pivot, r1, r2, r3, s1, s2, s3.
    """
    pivot = (high + low + close) / 3
    
    r1 = 2 * pivot - low
    r2 = pivot + (high - low)
    r3 = high + 2 * (pivot - low)
    
    s1 = 2 * pivot - high
    s2 = pivot - (high - low)
    s3 = low - 2 * (high - pivot)
    
    return {
        "pivot": round(pivot, 2),
        "r1": round(r1, 2),
        "r2": round(r2, 2),
        "r3": round(r3, 2),
        "s1": round(s1, 2),
        "s2": round(s2, 2),
        "s3": round(s3, 2),
    }


# ---------------------------------------------------------------------------
# Volume Analysis
# ---------------------------------------------------------------------------


def analyze_volume(volumes: list[float], period: int = 20) -> dict[str, Any]:
    """Analyze volume relative to average.
    
    Args:
        volumes: List of volume values.
        period: Period for average calculation.
        
    Returns:
        Dict with current, average, ratio, signal.
    """
    result = {
        "current": 0,
        "average": 0,
        "ratio": 0,
        "signal": "neutral"
    }
    
    if not volumes:
        return result
    
    current = volumes[-1] if volumes else 0
    avg_volume = sum(volumes[-period:]) / min(len(volumes), period) if volumes else 0
    
    result["current"] = current
    result["average"] = round(avg_volume, 0)
    
    if avg_volume > 0:
        ratio = current / avg_volume
        result["ratio"] = round(ratio, 2)
        
        if ratio >= 1.5:
            result["signal"] = "high"
        elif ratio >= 1.0:
            result["signal"] = "above_average"
        elif ratio >= 0.7:
            result["signal"] = "average"
        else:
            result["signal"] = "low"
    
    return result


# ---------------------------------------------------------------------------
# Combined Indicator Calculation
# ---------------------------------------------------------------------------


def calculate_all_indicators(candles: list[dict[str, Any]]) -> dict[str, Any]:
    """Calculate all technical indicators from candle data.
    
    Args:
        candles: List of OHLCV candles (oldest to newest).
                 Each candle: {open, high, low, close, volume}
                 
    Returns:
        Dict with all indicator values and signals.
    """
    result = {
        "ma20": None,
        "ma50": None,
        "rsi14": None,
        "adx14": None,
        "plus_di": None,
        "minus_di": None,
        "supertrend": None,
        "supertrend_trend": None,
        "vwap": None,
        "volume": None,
        "pivots": None,
        "trend_strength": "weak",
        "momentum": "neutral",
    }
    
    if not candles:
        return result
    
    # Extract OHLCV data
    opens = [_safe_float(c.get("open")) for c in candles]
    highs = [_safe_float(c.get("high")) for c in candles]
    lows = [_safe_float(c.get("low")) for c in candles]
    closes = [_safe_float(c.get("close")) for c in candles]
    volumes = [_safe_float(c.get("volume")) for c in candles]
    
    # Moving Averages
    result["ma20"] = calculate_ma(closes, 20)
    result["ma50"] = calculate_ma(closes, 50)
    
    # RSI
    result["rsi14"] = calculate_rsi(closes, 14)
    
    # ADX with DI
    adx_data = calculate_adx(highs, lows, closes, 14)
    result["adx14"] = adx_data["adx"]
    result["plus_di"] = adx_data["plus_di"]
    result["minus_di"] = adx_data["minus_di"]
    
    # Supertrend
    st_data = calculate_supertrend(highs, lows, closes, 10, 3.0)
    result["supertrend"] = st_data["value"]
    result["supertrend_trend"] = st_data["trend"]
    
    # VWAP (intraday)
    result["vwap"] = calculate_vwap(highs, lows, closes, volumes)
    
    # Volume analysis
    result["volume"] = analyze_volume(volumes)
    
    # Pivot Points (from previous candle)
    if len(candles) >= 2:
        prev = candles[-2]
        result["pivots"] = calculate_pivots(
            _safe_float(prev.get("high")),
            _safe_float(prev.get("low")),
            _safe_float(prev.get("close"))
        )
    
    # Derive trend strength
    adx = result["adx14"]
    if adx is not None:
        if adx >= 25:
            result["trend_strength"] = "strong"
        elif adx >= 20:
            result["trend_strength"] = "moderate"
        else:
            result["trend_strength"] = "weak"
    
    # Derive momentum
    rsi = result["rsi14"]
    if rsi is not None:
        if rsi >= 60:
            result["momentum"] = "bullish"
        elif rsi <= 40:
            result["momentum"] = "bearish"
        else:
            result["momentum"] = "neutral"
    
    return result


# ---------------------------------------------------------------------------
# API-Friendly Wrappers for Dashboard
# ---------------------------------------------------------------------------


def calculate_indicators(candles: list[dict[str, Any]], spot_price: float = 0.0) -> dict[str, Any]:
    """Calculate indicators for the dashboard API.
    
    Returns a dict with indicator values and signals for UI display.
    
    Args:
        candles: List of OHLCV candles.
        spot_price: Current spot price for signal calculation.
        
    Returns:
        Dict with ma20, ma50, rsi, adx, supertrend, vwap + signals.
    """
    raw = calculate_all_indicators(candles)
    
    # Build UI-friendly response with signals
    result = {
        "ma20": raw.get("ma20"),
        "ma50": raw.get("ma50"),
        "rsi": raw.get("rsi14"),
        "adx": raw.get("adx14"),
        "plus_di": raw.get("plus_di"),
        "minus_di": raw.get("minus_di"),
        "supertrend": raw.get("supertrend"),
        "vwap": raw.get("vwap"),
        "volume": raw.get("volume"),
    }
    
    # Add trend signal (MA20 vs MA50)
    ma20 = raw.get("ma20")
    ma50 = raw.get("ma50")
    if ma20 and ma50:
        if spot_price > ma20 > ma50:
            result["trend_signal"] = "Bullish"
        elif spot_price < ma20 < ma50:
            result["trend_signal"] = "Bearish"
        elif spot_price > ma20:
            result["trend_signal"] = "Above MA20"
        elif spot_price < ma20:
            result["trend_signal"] = "Below MA20"
        else:
            result["trend_signal"] = "Neutral"
    else:
        result["trend_signal"] = None
    
    # Add RSI signal
    rsi = raw.get("rsi14")
    if rsi is not None:
        if rsi >= 70:
            result["rsi_signal"] = "Overbought"
        elif rsi >= 60:
            result["rsi_signal"] = "Bullish"
        elif rsi <= 30:
            result["rsi_signal"] = "Oversold"
        elif rsi <= 40:
            result["rsi_signal"] = "Bearish"
        else:
            result["rsi_signal"] = "Neutral"
    else:
        result["rsi_signal"] = None
    
    # Add ADX signal
    adx = raw.get("adx14")
    plus_di = raw.get("plus_di")
    minus_di = raw.get("minus_di")
    if adx is not None and plus_di is not None and minus_di is not None:
        if adx >= 25:
            if plus_di > minus_di:
                result["adx_signal"] = "Strong Bullish"
            else:
                result["adx_signal"] = "Strong Bearish"
        elif adx >= 20:
            result["adx_signal"] = "Trending"
        else:
            result["adx_signal"] = "Weak/Range"
    else:
        result["adx_signal"] = None
    
    # Add Supertrend signal
    st_trend = raw.get("supertrend_trend")
    st_value = raw.get("supertrend")
    if st_trend:
        if st_trend == "bullish":
            result["supertrend_signal"] = "Buy"
        else:
            result["supertrend_signal"] = "Sell"
    else:
        result["supertrend_signal"] = None
    
    # Add VWAP signal
    vwap = raw.get("vwap")
    if vwap and spot_price > 0:
        if spot_price > vwap * 1.002:  # > 0.2% above
            result["vwap_signal"] = "Above VWAP"
        elif spot_price < vwap * 0.998:  # < 0.2% below
            result["vwap_signal"] = "Below VWAP"
        else:
            result["vwap_signal"] = "At VWAP"
    else:
        result["vwap_signal"] = None
    
    return result


def calculate_pivot_points(candles: list[dict[str, Any]]) -> dict[str, float]:
    """Calculate pivot points from previous day's OHLC.
    
    Uses the high/low/close from the most recent complete candle
    to calculate standard pivot points.
    
    Args:
        candles: List of OHLCV candles (oldest to newest).
        
    Returns:
        Dict with pivot, r1, r2, s1, s2 values.
    """
    if not candles or len(candles) < 2:
        return {}
    
    # Use the second-to-last candle (most recent complete)
    prev = candles[-2]
    high = _safe_float(prev.get("high"))
    low = _safe_float(prev.get("low"))
    close = _safe_float(prev.get("close"))
    
    if high == 0 or low == 0 or close == 0:
        return {}
    
    pivots = calculate_pivots(high, low, close)
    
    # Return simplified version for dashboard
    return {
        "pivot": pivots.get("pivot"),
        "r1": pivots.get("r1"),
        "r2": pivots.get("r2"),
        "s1": pivots.get("s1"),
        "s2": pivots.get("s2"),
    }
