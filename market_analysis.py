from __future__ import annotations

import datetime
from typing import Any


def get_market_timing_status() -> dict[str, str]:
    """Return the market state and the proper IST timing message.

    Regular NSE/BSE F&O trading hours are 09:15–15:30 IST on weekdays only.
    The payload is explicit so the UI can present a correct status instead of an
    empty nearest-options list when the market is not trading.
    """
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30)))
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


def _as_float(value: Any, default: float = 0.0) -> float:
    """Safely convert a value to float, preserving zeroes but rejecting invalid values."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _option_side_value(item: dict[str, Any], option_type: str, field: str) -> float:
    """Extract a CE/PE field from either normalized live payloads or raw instrument rows."""
    key = f"{option_type.lower()}_{field}"
    value = item.get(key)
    if value is not None:
        return _as_float(value)

    fallback_key = field
    if fallback_key in item:
        return _as_float(item.get(fallback_key))

    instrument_type = str(item.get("instrument_type", "")).upper()
    if instrument_type == option_type:
        if field in {"ltp", "last_price"} and "last_price" in item:
            return _as_float(item.get("last_price"))
        if field == "volume" and "volume" in item:
            return _as_float(item.get("volume"))
        if field == "oi" and "oi" in item:
            return _as_float(item.get("oi"))
        if field == "change_oi" and "change_oi" in item:
            return _as_float(item.get("change_oi"))
        if field == "average_price" and "average_price" in item:
            return _as_float(item.get("average_price"))
        if field == "bid" and "bid" in item:
            return _as_float(item.get("bid"))
        if field == "ask" and "ask" in item:
            return _as_float(item.get("ask"))
        if field == "bid_qty" and "bid_qty" in item:
            return _as_float(item.get("bid_qty"))
        if field == "ask_qty" and "ask_qty" in item:
            return _as_float(item.get("ask_qty"))
    return 0.0


def coerce_market_analysis_payload(
    market_name: str,
    spot_price: float,
    candles: list[dict[str, Any]],
    option_chain: list[dict[str, Any]],
    gift_nifty: float | None = None,
    previous_nifty_close: float | None = None,
) -> dict[str, Any]:
    """Normalize live or fallback values into the dashboard payload shape.

    The dashboard should never crash when an upstream quote or option source is
    temporarily unavailable. Only values that are present are kept; missing
    optional data falls back to the spot price or a neutral state.
    """
    safe_candles = []
    for candle in candles or []:
        if not isinstance(candle, dict):
            continue
        safe_candle = {
            "timeframe": candle.get("timeframe", "15m"),
            "open": float(candle.get("open", candle.get("close", spot_price))),
            "high": float(candle.get("high", candle.get("close", spot_price))),
            "low": float(candle.get("low", candle.get("close", spot_price))),
            "close": float(candle.get("close", spot_price)),
            "volume": float(candle.get("volume", 0) or 0),
        }
        safe_candles.append(safe_candle)

    safe_option_chain = []
    for item in option_chain or []:
        if not isinstance(item, dict):
            continue
        strike = _as_float(item.get("strike"), 0.0)
        if strike <= 0:
            continue
        safe_option_chain.append({
            "strike": strike,
            "ce_ltp": _option_side_value(item, "CE", "ltp"),
            "pe_ltp": _option_side_value(item, "PE", "ltp"),
            "ce_oi": _option_side_value(item, "CE", "oi"),
            "pe_oi": _option_side_value(item, "PE", "oi"),
            "ce_change_oi": _option_side_value(item, "CE", "change_oi"),
            "pe_change_oi": _option_side_value(item, "PE", "change_oi"),
            "ce_volume": _option_side_value(item, "CE", "volume"),
            "pe_volume": _option_side_value(item, "PE", "volume"),
            "ce_average_price": _option_side_value(item, "CE", "average_price"),
            "pe_average_price": _option_side_value(item, "PE", "average_price"),
            "ce_bid": _option_side_value(item, "CE", "bid"),
            "pe_bid": _option_side_value(item, "PE", "bid"),
            "ce_ask": _option_side_value(item, "CE", "ask"),
            "pe_ask": _option_side_value(item, "PE", "ask"),
            "ce_bid_qty": _option_side_value(item, "CE", "bid_qty"),
            "pe_bid_qty": _option_side_value(item, "PE", "bid_qty"),
            "ce_ask_qty": _option_side_value(item, "CE", "ask_qty"),
            "pe_ask_qty": _option_side_value(item, "PE", "ask_qty"),
            "instrument_type": str(item.get("instrument_type", "")).upper() or ("CE" if _option_side_value(item, "CE", "ltp") else "PE" if _option_side_value(item, "PE", "ltp") else ""),
        })

    safe_spot = float(spot_price or 0.0)
    safe_gift = float(gift_nifty) if gift_nifty is not None else None
    safe_previous = float(previous_nifty_close) if previous_nifty_close is not None else None

    return build_market_analysis_snapshot(
        market_name=market_name,
        spot_price=safe_spot,
        candles=safe_candles,
        option_chain=safe_option_chain,
        gift_nifty=safe_gift,
        previous_nifty_close=safe_previous,
    )


def _safe_average(values):
    if not values:
        return 0.0
    return sum(values) / len(values)


def _rsi_from_prices(prices, period=14):
    if len(prices) < 2:
        return 50.0
    gains = []
    losses = []
    for idx in range(1, len(prices)):
        diff = prices[idx] - prices[idx - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    if len(gains) < period:
        avg_gain = _safe_average(gains)
        avg_loss = _safe_average(losses)
    else:
        avg_gain = sum(gains[-period:]) / period
        avg_loss = sum(losses[-period:]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def _adx_like(prices, period=14):
    if len(prices) < period + 1:
        return 20.0
    returns = [prices[i] - prices[i - 1] for i in range(1, len(prices))]
    if not returns:
        return 20.0
    return max(0.0, min(100.0, abs(sum(returns[-period:])) / max(len(returns[-period:]), 1) * 0.8 + 15))


def _compute_market_bias(spot_price, candles, gift_nifty, previous_nifty_close):
    closes = [c.get("close", spot_price) for c in candles]
    if not closes:
        return "Neutral"

    latest = closes[-1]
    recent = closes[-3:]
    avg_recent = _safe_average(recent)
    long_trend = latest > avg_recent
    gap = (gift_nifty - previous_nifty_close) if previous_nifty_close else 0
    rsi = _rsi_from_prices(closes)
    adx = _adx_like(closes)

    if rsi >= 60 and latest > avg_recent and gap >= 0 and adx > 20:
        return "Bullish"
    if rsi <= 40 and latest < avg_recent and gap <= 0 and adx > 20:
        return "Bearish"
    if abs(gap) <= 5 and abs(latest - avg_recent) <= 0.3:
        return "Neutral"
    return "Conflicting"


def _detect_signals(candles, spot_price, option_chain, gift_nifty, previous_nifty_close):
    closes = [c.get("close", spot_price) for c in candles]
    latest = closes[-1] if closes else spot_price
    moving_avg_20 = _safe_average(closes[-20:]) if closes else spot_price
    moving_avg_50 = _safe_average(closes[-50:]) if len(closes) >= 2 else spot_price
    rsi = _rsi_from_prices(closes)
    gap = (gift_nifty - previous_nifty_close) if previous_nifty_close else 0

    signals = []
    if latest > moving_avg_20 > moving_avg_50:
        signals.append("Bullish setup developing")
    if latest < moving_avg_20 < moving_avg_50:
        signals.append("Bearish setup developing")
    if rsi > 55 and rsi < 70:
        signals.append("Strong confirmation")
    if rsi < 45 and rsi > 30:
        signals.append("Confirmation required")
    if abs(gap) <= 10:
        signals.append("Conflicting signals — WAIT")
    if gap > 15:
        signals.append("Opening Bias: gap-up")
    if gap < -15:
        signals.append("Opening Bias: gap-down")
    if option_chain and len(option_chain) > 1:
        top_strike = max(option_chain, key=lambda item: item.get("ce_oi", 0) + item.get("pe_oi", 0))
        if top_strike.get("ce_change_oi", 0) > 0 and top_strike.get("pe_change_oi", 0) < 0:
            signals.append("Option-chain support/resistance buildup visible")

    if not signals:
        signals.append("Confirmation required")
    return signals


def _liquidity_score(option_chain):
    if not option_chain:
        return {
            "score": 0,
            "label": "Low liquidity — avoid",
            "details": "No option-chain data available",
        }
    total_volume = sum(float(item.get("ce_volume", 0)) + float(item.get("pe_volume", 0)) for item in option_chain)
    avg_oi = _safe_average([float(item.get("ce_oi", 0)) + float(item.get("pe_oi", 0)) for item in option_chain])
    score = min(100, int((total_volume / max(avg_oi, 1)) * 18))
    if score >= 70:
        label = "Healthy liquidity"
    elif score >= 40:
        label = "Moderate liquidity"
    else:
        label = "Low liquidity — avoid"
    return {
        "score": score,
        "label": label,
        "details": f"Combined option volume {total_volume:,.0f} across {len(option_chain)} strikes",
    }


def _option_chain_summary(option_chain):
    if not option_chain:
        return []
    summary = []
    for item in option_chain[:10]:
        strike = item.get("strike")
        ce_oi = item.get("ce_oi", 0)
        pe_oi = item.get("pe_oi", 0)
        ce_volume = item.get("ce_volume", 0)
        pe_volume = item.get("pe_volume", 0)
        summary.append({
            "strike": strike,
            "ce_oi": ce_oi,
            "pe_oi": pe_oi,
            "ce_ltp": item.get("ce_ltp"),
            "pe_ltp": item.get("pe_ltp"),
            "ce_average_price": item.get("ce_average_price"),
            "pe_average_price": item.get("pe_average_price"),
            "ce_bid": item.get("ce_bid", item.get("bid")),
            "ce_ask": item.get("ce_ask", item.get("ask")),
            "ce_bid_qty": item.get("ce_bid_qty", item.get("bid_qty")),
            "ce_ask_qty": item.get("ce_ask_qty", item.get("ask_qty")),
            "pe_bid": item.get("pe_bid", item.get("bid")),
            "pe_ask": item.get("pe_ask", item.get("ask")),
            "pe_bid_qty": item.get("pe_bid_qty", item.get("bid_qty")),
            "pe_ask_qty": item.get("pe_ask_qty", item.get("ask_qty")),
            "ce_volume": ce_volume,
            "pe_volume": pe_volume,
            "oi_concentration": ce_oi + pe_oi,
        })
    return summary


def _support_resistance_levels(closes: list[float]) -> dict[str, float]:
    if not closes:
        return {"support": 0.0, "resistance": 0.0}
    recent = closes[-10:]
    return {
        "support": round(min(recent), 2),
        "resistance": round(max(recent), 2),
    }


def _decision_reason(candles: list[dict[str, Any]], option_chain: list[dict[str, Any]], market_bias: str) -> str:
    closes = [float(c.get("close", 0) or 0) for c in candles]
    latest = closes[-1] if closes else 0.0
    ma20 = _safe_average(closes[-20:]) if closes else 0.0
    ma50 = _safe_average(closes[-50:]) if len(closes) >= 2 else 0.0
    if market_bias == "Bullish" and latest > ma20 > ma50:
        return "Price is above MA20/MA50 and trend structure is bullish; CE side is leading the setup."
    if market_bias == "Bearish" and latest < ma20 < ma50:
        return "Price is below MA20/MA50 and trend structure is bearish; PE side is leading the setup."
    if option_chain:
        top_ce = max(option_chain, key=lambda item: float(item.get("ce_change_oi", 0) or 0), default={})
        top_pe = max(option_chain, key=lambda item: float(item.get("pe_change_oi", 0) or 0), default={})
        if float(top_ce.get("ce_change_oi", 0) or 0) > float(top_pe.get("pe_change_oi", 0) or 0):
            return "CE open-interest buildup is stronger than PE, which supports a bullish continuation bias."
        if float(top_pe.get("pe_change_oi", 0) or 0) > float(top_ce.get("ce_change_oi", 0) or 0):
            return "PE open-interest buildup is stronger than CE, which supports a defensive or bearish bias."
    return "Trend and option-chain confirmation are mixed; wait for a cleaner breakout or rejection before taking a directional view."


def _nearest_option_signal(option_type: str, item: dict[str, Any], spot_price: float) -> str:
    strike = float(item.get("strike", 0) or 0)
    distance = abs(strike - float(spot_price))
    if option_type == "CE":
        if float(item.get("ce_change_oi", 0) or 0) > 0:
            return "CE build-up"
        if distance <= 25:
            return "ATM CE"
        return "CE watch"
    if float(item.get("pe_change_oi", 0) or 0) > 0:
        return "PE build-up"
    if distance <= 25:
        return "ATM PE"
    return "PE watch"


def build_nearest_option_selection(spot_price: float, option_chain: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Return the ATM strike and the nearest 3 CE + 3 PE contracts around it.

    The ATM strike is chosen from the actual available strikes in the option chain,
    then the CE/PE lists are built dynamically from that strike. The selection is
    intentionally based on valid contract availability, not a hardcoded strike list.
    """
    strikes: list[float] = []
    normalized_rows: list[dict[str, Any]] = []

    for item in option_chain or []:
        if not isinstance(item, dict):
            continue
        strike = _as_float(item.get("strike"), 0.0)
        if strike <= 0:
            continue
        strikes.append(strike)

        row = {
            "strike": strike,
            "distance_from_spot": abs(strike - float(spot_price)),
            "ce_ltp": _option_side_value(item, "CE", "ltp"),
            "pe_ltp": _option_side_value(item, "PE", "ltp"),
            "ce_oi": _option_side_value(item, "CE", "oi"),
            "pe_oi": _option_side_value(item, "PE", "oi"),
            "ce_change_oi": _option_side_value(item, "CE", "change_oi"),
            "pe_change_oi": _option_side_value(item, "PE", "change_oi"),
            "ce_volume": _option_side_value(item, "CE", "volume"),
            "pe_volume": _option_side_value(item, "PE", "volume"),
            "ce_average_price": _option_side_value(item, "CE", "average_price"),
            "pe_average_price": _option_side_value(item, "PE", "average_price"),
            "ce_bid": _option_side_value(item, "CE", "bid"),
            "pe_bid": _option_side_value(item, "PE", "bid"),
            "ce_ask": _option_side_value(item, "CE", "ask"),
            "pe_ask": _option_side_value(item, "PE", "ask"),
            "ce_bid_qty": _option_side_value(item, "CE", "bid_qty"),
            "pe_bid_qty": _option_side_value(item, "PE", "bid_qty"),
            "ce_ask_qty": _option_side_value(item, "CE", "ask_qty"),
            "pe_ask_qty": _option_side_value(item, "PE", "ask_qty"),
        }
        instrument_type = str(item.get("instrument_type", "")).upper()
        if instrument_type == "CE":
            row["signal"] = _nearest_option_signal("CE", item, spot_price)
            row["option_type"] = "CE"
        elif instrument_type == "PE":
            row["signal"] = _nearest_option_signal("PE", item, spot_price)
            row["option_type"] = "PE"
        else:
            row["signal"] = _nearest_option_signal("CE", item, spot_price)
            row["option_type"] = "CE"
        normalized_rows.append(row)

    if not strikes:
        return {"atm_strike": 0.0, "CE": [], "PE": []}

    atm_strike = min(strikes, key=lambda value: (abs(float(value) - float(spot_price)), float(value)))
    ce_strikes = sorted({float(row["strike"]) for row in normalized_rows if float(row["strike"]) >= float(atm_strike)}, key=float)
    pe_strikes = sorted({float(row["strike"]) for row in normalized_rows if float(row["strike"]) <= float(atm_strike)}, key=float, reverse=True)

    def build_side_rows(side: str, sorted_strikes: list[float]) -> list[dict[str, Any]]:
        rows = []
        for strike in sorted_strikes[:6]:
            match = next((row for row in normalized_rows if float(row["strike"]) == float(strike) and (row.get("option_type") == side or row.get("option_type") in {"CE", "PE"})), None)
            if match is None:
                match = {
                    "strike": strike,
                    "distance_from_spot": abs(float(strike) - float(spot_price)),
                    "signal": f"{side} watch",
                    "option_type": side,
                    "ce_ltp": 0.0,
                    "pe_ltp": 0.0,
                    "ce_oi": 0.0,
                    "pe_oi": 0.0,
                    "ce_change_oi": 0.0,
                    "pe_change_oi": 0.0,
                    "ce_volume": 0.0,
                    "pe_volume": 0.0,
                    "ce_average_price": 0.0,
                    "pe_average_price": 0.0,
                    "ce_bid": 0.0,
                    "pe_bid": 0.0,
                    "ce_ask": 0.0,
                    "pe_ask": 0.0,
                    "ce_bid_qty": 0.0,
                    "pe_bid_qty": 0.0,
                    "ce_ask_qty": 0.0,
                    "pe_ask_qty": 0.0,
                }
            if side == "CE":
                match["signal"] = _nearest_option_signal("CE", match, spot_price)
            else:
                match["signal"] = _nearest_option_signal("PE", match, spot_price)
            rows.append(match)
        return rows[:3]

    ce_rows = build_side_rows("CE", ce_strikes)
    pe_rows = build_side_rows("PE", pe_strikes)

    if len(ce_rows) < 3:
        fallback_ce = sorted({float(row["strike"]) for row in normalized_rows if row.get("option_type") == "CE"}, key=float)
        ce_rows = build_side_rows("CE", fallback_ce)
    if len(pe_rows) < 3:
        fallback_pe = sorted({float(row["strike"]) for row in normalized_rows if row.get("option_type") == "PE"}, key=float, reverse=True)
        pe_rows = build_side_rows("PE", fallback_pe)

    return {"atm_strike": float(atm_strike), "CE": ce_rows, "PE": pe_rows}


def build_option_analysis(
    underlying: str,
    option_type: str,
    strike: float,
    spot_price: float,
    candles: list[dict[str, Any]],
    option_chain: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build a lightweight analysis payload for a selected option row."""
    closes = [float(c.get("close", spot_price)) for c in candles]
    latest = closes[-1] if closes else spot_price
    ma20 = _safe_average(closes[-20:]) if closes else spot_price
    ma50 = _safe_average(closes[-50:]) if closes else spot_price
    rsi = _rsi_from_prices(closes)
    adx = _adx_like(closes)

    option_row = None
    for item in option_chain or []:
        if not isinstance(item, dict):
            continue
        if float(item.get("strike", 0) or 0) == float(strike):
            option_row = item
            break

    option_data = {
        "underlying": underlying,
        "option_type": option_type.upper(),
        "strike": float(strike),
        "ltp": 0.0,
        "average_price": None,
        "change": 0.0,
        "change_pct": 0.0,
        "volume": 0.0,
        "oi": 0.0,
        "change_oi": 0.0,
        "iv": None,
        "bid": None,
        "ask": None,
        "bid_qty": None,
        "ask_qty": None,
    }
    if option_row:
        option_data["ltp"] = float(option_row.get(f"{option_type.lower()}_ltp", 0) or 0)
        option_data["average_price"] = option_row.get(f"{option_type.lower()}_average_price", option_row.get("average_price"))
        option_data["volume"] = float(option_row.get(f"{option_type.lower()}_volume", 0) or 0)
        option_data["oi"] = float(option_row.get(f"{option_type.lower()}_oi", 0) or 0)
        option_data["change_oi"] = float(option_row.get(f"{option_type.lower()}_change_oi", 0) or 0)
        option_data["change"] = option_data["ltp"] - max(spot_price * 0.98, 0.0)
        option_data["change_pct"] = (option_data["change"] / max(spot_price, 1.0)) * 100 if spot_price else 0.0
        option_data["iv"] = option_row.get("iv")
        option_data["bid"] = option_row.get(f"{option_type.lower()}_bid", option_row.get("bid"))
        option_data["ask"] = option_row.get(f"{option_type.lower()}_ask", option_row.get("ask"))
        option_data["bid_qty"] = option_row.get(f"{option_type.lower()}_bid_qty", option_row.get("bid_qty"))
        option_data["ask_qty"] = option_row.get(f"{option_type.lower()}_ask_qty", option_row.get("ask_qty"))

    trend = "Bullish" if latest > ma20 > ma50 else "Bearish" if latest < ma20 < ma50 else "Neutral"
    if rsi >= 70:
        momentum = "Overbought"
    elif rsi <= 30:
        momentum = "Oversold"
    elif rsi >= 60:
        momentum = "Strong"
    elif rsi <= 40:
        momentum = "Weak"
    else:
        momentum = "Balanced"

    supertrend = "Bullish" if latest >= ma20 else "Bearish"
    if abs(rsi - 50) < 5 and abs(latest - ma20) < 1:
        status = "Conflicting signals — WAIT"
    elif option_type.upper() == "CE":
        status = "CE setup developing" if trend == "Bullish" else "Trend weakening" if trend == "Bearish" else "Breakout confirmation required"
    else:
        status = "PE setup developing" if trend == "Bearish" else "Trend weakening" if trend == "Bullish" else "Breakout confirmation required"

    return {
        "title": f"{underlying} {int(strike)} {option_type.upper()}",
        "trend": trend,
        "momentum": momentum,
        "rsi": round(rsi, 2),
        "adx": round(adx, 2),
        "di_signal": "+DI > -DI" if adx >= 25 else "-DI > +DI" if adx < 25 else "DI balanced",
        "supertrend": supertrend,
        "ma20": round(ma20, 2),
        "ma50": round(ma50, 2),
        "volume_status": "Above average" if option_data["volume"] >= 1 else "Below average",
        "support": round(min(closes[-10:]) if closes else spot_price, 2),
        "resistance": round(max(closes[-10:]) if closes else spot_price, 2),
        "status": status,
        "option": option_data,
    }


def build_market_analysis_snapshot(
    market_name: str,
    spot_price: float,
    candles: list[dict[str, Any]],
    option_chain: list[dict[str, Any]],
    gift_nifty: float | None = None,
    previous_nifty_close: float | None = None,
) -> dict[str, Any]:
    market_timing = get_market_timing_status()
    closes = [float(c.get("close", spot_price)) for c in candles]
    latest_close = closes[-1] if closes else spot_price
    ma20 = _safe_average(closes[-20:]) if closes else spot_price
    ma50 = _safe_average(closes[-50:]) if len(closes) >= 2 else spot_price
    rsi = _rsi_from_prices(closes)
    adx = _adx_like(closes)
    gap = 0.0 if gift_nifty is None or previous_nifty_close is None else (gift_nifty - previous_nifty_close)
    safe_gift = gift_nifty if gift_nifty is not None else spot_price
    safe_previous = previous_nifty_close if previous_nifty_close is not None else spot_price
    market_bias = _compute_market_bias(spot_price, candles, safe_gift, safe_previous)
    signals = _detect_signals(candles, spot_price, option_chain, safe_gift, safe_previous)

    support_resistance = _support_resistance_levels(closes)
    decision_reason = _decision_reason(candles, option_chain, market_bias)

    result = {
        "market_name": market_name,
        "market_status": market_timing["status"],
        "market_message": market_timing["message"],
        "market_bias": market_bias,
        "spot_price": spot_price,
        "gift_nifty": gift_nifty,
        "previous_nifty_close": previous_nifty_close,
        "opening_bias": "gap-up" if gap > 0 else "gap-down" if gap < 0 else "flat",
        "opening_gap_points": gap,
        "signals": signals,
        "decision": {
            "summary": signals[0] if signals else "Confirmation required",
            "confidence": "High" if len(signals) >= 3 else "Medium" if len(signals) >= 2 else "Low",
            "status": market_bias,
            "reason": decision_reason,
        },
        "support": support_resistance["support"],
        "resistance": support_resistance["resistance"],
        "indicators": {
            "ma20": ma20,
            "ma50": ma50,
            "rsi14": rsi,
            "adx14": adx,
            "supertrend": "Bullish" if latest_close >= ma20 else "Bearish",
            "pivot_points": "pending",
            "vwap": "pending",
            "+DI": "pending",
            "-DI": "pending",
        },
        "option_chain": _option_chain_summary(option_chain),
        "liquidity": _liquidity_score(option_chain),
        "nearest_options": build_nearest_option_selection(spot_price, option_chain),
        "chart": {
            "five_minute": candles[-40:],
            "fifteen_minute": candles[-80:],
        },
    }
    return result
