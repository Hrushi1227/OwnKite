"""Option chain builder with live market data.

Builds the option chain by:
1. Getting instrument metadata from instrument_cache
2. Fetching live quotes from Kite API
3. Merging instrument + quote data
4. Calculating ATM and nearest options
"""

from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)


# Strike gaps for different indices
STRIKE_GAPS = {
    "NIFTY": 50,
    "BANKNIFTY": 100,
    "SENSEX": 100,
    "FINNIFTY": 50,
}


def calculate_strike_gap(underlying: str) -> int:
    """Get the strike gap for an underlying.
    
    Args:
        underlying: NIFTY, BANKNIFTY, SENSEX, etc.
        
    Returns:
        Strike gap in points.
    """
    return STRIKE_GAPS.get(underlying.upper(), 50)


def get_atm_strike(spot_price: float, strike_gap: int) -> float:
    """Calculate the ATM strike for a given spot price.
    
    Args:
        spot_price: Current underlying price.
        strike_gap: Strike interval.
        
    Returns:
        ATM strike price.
    """
    return round(spot_price / strike_gap) * strike_gap


def get_nearest_options(
    option_chain: list[dict[str, Any]],
    spot_price: float,
    strike_gap: int,
    count: int = 3
) -> dict[str, list[dict[str, Any]]]:
    """Get the nearest CE and PE options around ATM.
    
    Args:
        option_chain: Full option chain data.
        spot_price: Current spot price.
        strike_gap: Strike gap for the underlying.
        count: Number of strikes on each side.
        
    Returns:
        Dict with CE list, PE list, and atm_strike.
    """
    atm_strike = get_atm_strike(spot_price, strike_gap)
    
    # Build strike sets
    ce_strikes = [atm_strike + i * strike_gap for i in range(count)]
    pe_strikes = [atm_strike - i * strike_gap for i in range(count)]
    
    # Filter option chain
    ce_options = []
    pe_options = []
    
    # Create lookup by strike
    strike_map = {}
    for item in option_chain:
        strike = item.get("strike")
        if strike not in strike_map:
            strike_map[strike] = {"ce": None, "pe": None}
        
        opt_type = item.get("instrument_type", "").upper()
        if opt_type == "CE":
            strike_map[strike]["ce"] = item
        elif opt_type == "PE":
            strike_map[strike]["pe"] = item
    
    # Helper to return None for zero or missing values
    def _or_null(val, allow_zero=False):
        """Return None if value is missing/invalid, else return value."""
        if val is None:
            return None
        if not allow_zero and val == 0:
            return None
        return val
    
    # Build CE list (ATM and OTM calls)
    for strike in ce_strikes:
        if strike in strike_map and strike_map[strike]["ce"]:
            ce_data = strike_map[strike]["ce"]
            ce_options.append({
                "strike": strike,
                "tradingsymbol": ce_data.get("tradingsymbol"),
                "instrument_token": ce_data.get("instrument_token"),
                "expiry": ce_data.get("expiry"),
                "option_type": "CE",
                "ltp": _or_null(ce_data.get("ltp")),
                "change": _or_null(ce_data.get("change"), allow_zero=True),  # Change can be 0
                "oi": _or_null(ce_data.get("oi"), allow_zero=True),  # OI can be 0 for new contracts
                "change_oi": _or_null(ce_data.get("change_oi"), allow_zero=True),  # Change OI can be 0
                "volume": _or_null(ce_data.get("volume"), allow_zero=True),  # Volume can be 0
                "bid": _or_null(ce_data.get("bid")),
                "ask": _or_null(ce_data.get("ask")),
                "bid_qty": _or_null(ce_data.get("bid_qty")),
                "ask_qty": _or_null(ce_data.get("ask_qty")),
                "spread": _or_null(ce_data.get("spread"), allow_zero=True),  # Spread can be 0
                "iv": ce_data.get("iv"),  # IV is already None if missing
            })
    
    # Build PE list (ATM and OTM puts)
    for strike in pe_strikes:
        if strike in strike_map and strike_map[strike]["pe"]:
            pe_data = strike_map[strike]["pe"]
            pe_options.append({
                "strike": strike,
                "tradingsymbol": pe_data.get("tradingsymbol"),
                "instrument_token": pe_data.get("instrument_token"),
                "expiry": pe_data.get("expiry"),
                "option_type": "PE",
                "ltp": _or_null(pe_data.get("ltp")),
                "change": _or_null(pe_data.get("change"), allow_zero=True),
                "oi": _or_null(pe_data.get("oi"), allow_zero=True),
                "change_oi": _or_null(pe_data.get("change_oi"), allow_zero=True),
                "volume": _or_null(pe_data.get("volume"), allow_zero=True),
                "bid": _or_null(pe_data.get("bid")),
                "ask": _or_null(pe_data.get("ask")),
                "bid_qty": _or_null(pe_data.get("bid_qty")),
                "ask_qty": _or_null(pe_data.get("ask_qty")),
                "spread": _or_null(pe_data.get("spread"), allow_zero=True),
                "iv": pe_data.get("iv"),
            })
    
    return {
        "CE": ce_options,
        "PE": pe_options,
        "atm_strike": atm_strike,
    }


def build_option_chain(
    kite_client,
    underlying: str,
    expiry: str,
    instruments: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Build option chain with live market data.
    
    Args:
        kite_client: Authenticated Kite client.
        underlying: NIFTY, BANKNIFTY, SENSEX.
        expiry: Expiry date (YYYY-MM-DD).
        instruments: Instrument metadata from instrument_cache.
        
    Returns:
        Option chain with live LTP, OI, volume, bid/ask data.
    """
    if not instruments:
        logger.warning("build_option_chain: no instruments provided")
        return []
    
    # Map exchange for quote lookup
    exchange_map = {
        "NIFTY": "NFO",
        "BANKNIFTY": "NFO",
        "FINNIFTY": "NFO",
        "SENSEX": "BFO",
    }
    exchange = exchange_map.get(underlying.upper(), "NFO")
    
    # Build quote symbols
    quote_symbols = []
    token_to_instrument = {}
    
    for inst in instruments:
        symbol = inst.get("tradingsymbol")
        token = inst.get("instrument_token")
        inst_exchange = inst.get("exchange", exchange)
        
        if symbol and token:
            quote_key = f"{inst_exchange}:{symbol}"
            quote_symbols.append(quote_key)
            token_to_instrument[token] = inst
    
    if not quote_symbols:
        logger.warning("build_option_chain: no valid symbols to quote")
        return instruments
    
    # Fetch quotes in batches (Kite limit ~500 per call)
    BATCH_SIZE = 400
    all_quotes = {}
    
    try:
        for i in range(0, len(quote_symbols), BATCH_SIZE):
            batch = quote_symbols[i:i + BATCH_SIZE]
            quotes = kite_client.quote(batch)
            all_quotes.update(quotes)
    except Exception as exc:
        logger.error("build_option_chain: quote fetch failed: %s", exc)
        return instruments
    
    # Helper to return None for missing values
    def _or_null(val, allow_zero=False):
        if val is None:
            return None
        if not allow_zero and val == 0:
            return None
        return val
    
    # Merge quote data into instruments
    enriched = []
    
    for inst in instruments:
        symbol = inst.get("tradingsymbol")
        inst_exchange = inst.get("exchange", exchange)
        quote_key = f"{inst_exchange}:{symbol}"
        
        quote = all_quotes.get(quote_key, {})
        
        # Calculate spread (returns None if no bid/ask)
        depth_buy = quote.get("depth", {}).get("buy", [{}])
        depth_sell = quote.get("depth", {}).get("sell", [{}])
        bid = depth_buy[0].get("price") if depth_buy else None
        ask = depth_sell[0].get("price") if depth_sell else None
        bid_qty = depth_buy[0].get("quantity") if depth_buy else None
        ask_qty = depth_sell[0].get("quantity") if depth_sell else None
        spread = round(ask - bid, 2) if (ask and bid) else None
        
        # Calculate change
        ltp = quote.get("last_price")
        prev_close = quote.get("ohlc", {}).get("close")
        change = round(ltp - prev_close, 2) if (ltp and prev_close) else None
        change_pct = round((change / prev_close * 100), 2) if (change and prev_close) else None
        
        # OI change - can be 0
        oi = quote.get("oi")
        oi_day_high = quote.get("oi_day_high")
        oi_day_low = quote.get("oi_day_low")
        change_oi = (oi_day_high - oi_day_low) if (oi_day_high is not None and oi_day_low is not None) else None
        
        enriched_inst = {
            **inst,
            "ltp": _or_null(ltp),
            "last_price": _or_null(ltp),
            "change": change,  # Can be 0 or negative
            "change_pct": change_pct,
            "oi": oi,  # Can be 0 for new contracts
            "change_oi": change_oi,  # Can be 0
            "volume": quote.get("volume"),  # Can be 0
            "average_price": _or_null(quote.get("average_price")),
            "bid": _or_null(bid),
            "ask": _or_null(ask),
            "bid_qty": _or_null(bid_qty),
            "ask_qty": _or_null(ask_qty),
            "spread": spread,  # Can be 0
            "ohlc": quote.get("ohlc", {}),
        }
        
        enriched.append(enriched_inst)
    
    return enriched


def analyze_option_liquidity(
    option: dict[str, Any]
) -> dict[str, Any]:
    """Analyze liquidity of a single option.
    
    Args:
        option: Option data with volume, OI, bid/ask.
        
    Returns:
        Liquidity analysis.
    """
    volume = option.get("volume", 0) or 0
    oi = option.get("oi", 0) or 0
    spread = option.get("spread", 0) or 0
    ltp = option.get("ltp", 0) or 1
    
    # Spread as percentage
    spread_pct = (spread / ltp * 100) if ltp > 0 else 100
    
    # Volume to OI ratio
    vol_oi_ratio = (volume / oi) if oi > 0 else 0
    
    # Score liquidity
    score = 0
    
    if volume >= 10000:
        score += 30
    elif volume >= 5000:
        score += 20
    elif volume >= 1000:
        score += 10
    
    if oi >= 100000:
        score += 30
    elif oi >= 50000:
        score += 20
    elif oi >= 10000:
        score += 10
    
    if spread_pct <= 0.5:
        score += 40
    elif spread_pct <= 1.0:
        score += 25
    elif spread_pct <= 2.0:
        score += 10
    
    # Label
    if score >= 70:
        label = "Excellent"
    elif score >= 50:
        label = "Good"
    elif score >= 30:
        label = "Moderate"
    else:
        label = "Poor"
    
    return {
        "score": score,
        "label": label,
        "spread_pct": round(spread_pct, 2),
        "vol_oi_ratio": round(vol_oi_ratio, 3),
    }
