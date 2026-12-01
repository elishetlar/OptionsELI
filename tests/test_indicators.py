import numpy as np
import pandas as pd

from optionseli.indicators import calculate_indicators


def test_indicators_have_expected_columns_and_no_future_dependency():
    idx = pd.bdate_range("2024-01-01", periods=220)
    base = pd.DataFrame({"Open": np.arange(220)+100, "High": np.arange(220)+102, "Low": np.arange(220)+98, "Close": np.arange(220)+101, "Volume": 1000}, index=idx)
    first = calculate_indicators(base)
    changed = base.copy(); changed.iloc[-1, changed.columns.get_loc("Close")] = 9999
    second = calculate_indicators(changed)
    assert {"RSI_14", "MACD", "SMA_200", "ATR_14", "REL_VOLUME", "ADX_14", "EMA_21"}.issubset(first.columns)
    assert "VWAP" not in first.columns  # Daily candles do not contain valid session VWAP.
    pd.testing.assert_series_equal(first.iloc[-2], second.iloc[-2])


def test_vwap_is_only_calculated_for_intraday_bars():
    index = pd.date_range("2026-12-01 09:30", periods=30, freq="5min", tz="America/New_York")
    close = np.linspace(100, 102, len(index))
    frame = pd.DataFrame({"Open": close, "High": close + .2, "Low": close - .2, "Close": close, "Volume": 1000}, index=index)
    result = calculate_indicators(frame)
    assert "VWAP" in result
    assert result.VWAP.notna().all()
