from market_analysis import build_market_analysis_snapshot, build_nearest_option_selection, coerce_market_analysis_payload


def test_market_analysis_requires_kite_session(client):
    response = client.get('/api/market-analysis?underlying=NIFTY')

    assert response.status_code == 401
    payload = response.get_json()
    assert 'Kite session required' in payload['error']


def test_coerce_market_analysis_payload_handles_missing_optional_values():
    result = coerce_market_analysis_payload(
        market_name="NIFTY 50",
        spot_price=24580,
        candles=[
            {"timeframe": "15m", "close": 24500, "high": 24540, "low": 24480, "volume": 1200},
            {"timeframe": "15m", "close": 24520, "high": 24580, "low": 24500, "volume": 1400},
            {"timeframe": "15m", "close": 24560, "high": 24610, "low": 24510, "volume": 1600},
            {"timeframe": "15m", "close": 24580, "high": 24640, "low": 24530, "volume": 1800},
        ],
        option_chain=[
            {"strike": 24500, "ce_ltp": 180.5, "pe_ltp": 165.2, "ce_oi": 110000, "pe_oi": 95000, "ce_change_oi": 2200, "pe_change_oi": -1800, "ce_volume": 5000, "pe_volume": 4500},
            {"strike": 24600, "ce_ltp": 120.4, "pe_ltp": 210.6, "ce_oi": 98000, "pe_oi": 101000, "ce_change_oi": -900, "pe_change_oi": 1400, "ce_volume": 4200, "pe_volume": 4700},
        ],
        gift_nifty=None,
        previous_nifty_close=None,
    )

    assert result["market_name"] == "NIFTY 50"
    assert result["market_bias"] in {"Bullish", "Bearish", "Neutral", "Conflicting"}
    assert result["liquidity"]["label"]


def test_build_market_analysis_snapshot_returns_expected_structure():
    candles = [
        {"timeframe": "15m", "close": 24500, "high": 24540, "low": 24480, "volume": 1200},
        {"timeframe": "15m", "close": 24520, "high": 24580, "low": 24500, "volume": 1400},
        {"timeframe": "15m", "close": 24560, "high": 24610, "low": 24510, "volume": 1600},
        {"timeframe": "15m", "close": 24580, "high": 24640, "low": 24530, "volume": 1800},
    ]
    option_chain = [
        {"strike": 24500, "ce_ltp": 180.5, "pe_ltp": 165.2, "ce_oi": 110000, "pe_oi": 95000, "ce_change_oi": 2200, "pe_change_oi": -1800, "ce_volume": 5000, "pe_volume": 4500},
        {"strike": 24600, "ce_ltp": 120.4, "pe_ltp": 210.6, "ce_oi": 98000, "pe_oi": 101000, "ce_change_oi": -900, "pe_change_oi": 1400, "ce_volume": 4200, "pe_volume": 4700},
    ]

    result = build_market_analysis_snapshot(
        market_name="NIFTY 50",
        spot_price=24580,
        candles=candles,
        option_chain=option_chain,
        gift_nifty=24620,
        previous_nifty_close=24530,
    )

    assert result["market_name"] == "NIFTY 50"
    assert result["market_bias"] in {"Bullish", "Bearish", "Neutral", "Conflicting"}
    assert "signals" in result
    assert "decision" in result
    assert "indicators" in result
    assert "option_chain" in result
    assert "liquidity" in result
    assert result["decision"]["summary"]


def test_build_nearest_option_selection_keeps_valid_strikes_when_live_metrics_are_zero():
    option_chain = [
        {"strike": 24500, "ce_ltp": 0, "pe_ltp": 0, "ce_oi": 0, "pe_oi": 0, "ce_change_oi": 0, "pe_change_oi": 0, "ce_volume": 0, "pe_volume": 0},
        {"strike": 24550, "ce_ltp": 0, "pe_ltp": 0, "ce_oi": 0, "pe_oi": 0, "ce_change_oi": 0, "pe_change_oi": 0, "ce_volume": 0, "pe_volume": 0},
        {"strike": 24600, "ce_ltp": 120, "pe_ltp": 0, "ce_oi": 1000, "pe_oi": 0, "ce_change_oi": 400, "pe_change_oi": 0, "ce_volume": 500, "pe_volume": 0},
    ]

    result = build_nearest_option_selection(24580, option_chain)

    assert result["CE"]
    assert result["PE"]
    assert {row["strike"] for row in result["CE"]}.issubset({24500, 24550, 24600})
    assert {row["strike"] for row in result["PE"]}.issubset({24500, 24550, 24600})


def test_build_market_analysis_snapshot_includes_market_status_metadata():
    result = build_market_analysis_snapshot(
        market_name="NIFTY 50",
        spot_price=24580,
        candles=[
            {"timeframe": "15m", "close": 24500, "high": 24540, "low": 24480, "volume": 1200},
            {"timeframe": "15m", "close": 24520, "high": 24580, "low": 24500, "volume": 1400},
            {"timeframe": "15m", "close": 24560, "high": 24610, "low": 24510, "volume": 1600},
            {"timeframe": "15m", "close": 24580, "high": 24640, "low": 24530, "volume": 1800},
        ],
        option_chain=[
            {"strike": 24500, "ce_ltp": 180.5, "pe_ltp": 165.2, "ce_oi": 110000, "pe_oi": 95000, "ce_change_oi": 2200, "pe_change_oi": -1800, "ce_volume": 5000, "pe_volume": 4500},
            {"strike": 24600, "ce_ltp": 120.4, "pe_ltp": 210.6, "ce_oi": 98000, "pe_oi": 101000, "ce_change_oi": -900, "pe_change_oi": 1400, "ce_volume": 4200, "pe_volume": 4700},
        ],
        gift_nifty=24620,
        previous_nifty_close=24530,
    )

    assert result["market_status"] in {"open", "pre_market", "closed"}
    assert result["market_message"]


def test_build_nearest_option_selection_uses_atm_then_nearest_ce_pe():
    option_chain = [
        {"strike": 24100, "instrument_type": "PE", "pe_ltp": 75.2, "pe_oi": 120000, "pe_change_oi": 2400, "pe_volume": 5000},
        {"strike": 24150, "instrument_type": "PE", "pe_ltp": 82.0, "pe_oi": 150000, "pe_change_oi": 2800, "pe_volume": 6100},
        {"strike": 24200, "instrument_type": "CE", "ce_ltp": 86.5, "ce_oi": 160000, "ce_change_oi": 2600, "ce_volume": 6500},
        {"strike": 24200, "instrument_type": "PE", "pe_ltp": 88.2, "pe_oi": 168000, "pe_change_oi": 2900, "pe_volume": 6700},
        {"strike": 24250, "instrument_type": "CE", "ce_ltp": 62.7, "ce_oi": 142000, "ce_change_oi": 2100, "ce_volume": 5800},
        {"strike": 24300, "instrument_type": "CE", "ce_ltp": 46.9, "ce_oi": 126000, "ce_change_oi": 1800, "ce_volume": 5100},
        {"strike": 24350, "instrument_type": "CE", "ce_ltp": 34.1, "ce_oi": 110000, "ce_change_oi": 1300, "ce_volume": 4400},
        {"strike": 24050, "instrument_type": "PE", "pe_ltp": 68.4, "pe_oi": 118000, "pe_change_oi": 2100, "pe_volume": 4900},
    ]

    result = build_nearest_option_selection(24152, option_chain)

    assert result["atm_strike"] == 24150
    assert [row["strike"] for row in result["CE"]] == [24150, 24200, 24250]
    assert [row["strike"] for row in result["PE"]] == [24150, 24100, 24050]
