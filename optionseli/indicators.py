from __future__ import annotations

import numpy as np
import pandas as pd


def calculate_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Return OHLCV data with standard, backward-looking indicators."""
    if df.empty:
        return df.copy()
    out = df.sort_index().copy()
    close, high, low = out["Close"], out["High"], out["Low"]
    for window in (20, 50, 200):
        out[f"SMA_{window}"] = close.rolling(window, min_periods=window).mean()
    for window in (9, 21, 50):
        out[f"EMA_{window}"] = close.ewm(span=window, adjust=False, min_periods=window).mean()
    for window in (20, 50, 200):
        out[f"SMA_{window}_SLOPE_5"] = out[f"SMA_{window}"].pct_change(5, fill_method=None)
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi = 100 - 100 / (1 + rs)
    out["RSI_14"] = rsi.where(loss.ne(0), 100).where(gain.ne(0), 0).where((gain + loss).ne(0), 50)
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    out["MACD"] = ema12 - ema26
    out["MACD_SIGNAL"] = out["MACD"].ewm(span=9, adjust=False).mean()
    out["MACD_HIST"] = out["MACD"] - out["MACD_SIGNAL"]
    out["RSI_CHANGE_5"] = out["RSI_14"].diff(5)
    out["ROC_5"] = close.pct_change(5, fill_method=None) * 100
    out["ROC_10"] = close.pct_change(10, fill_method=None) * 100
    out["ROC_20"] = close.pct_change(20, fill_method=None) * 100
    previous_close = close.shift(1)
    true_range = pd.concat(
        [(high - low), (high - previous_close).abs(), (low - previous_close).abs()], axis=1
    ).max(axis=1)
    out["ATR_14"] = true_range.rolling(14, min_periods=14).mean()
    out["ATR_PERCENT"] = out["ATR_14"] / close * 100
    log_returns = np.log(close / close.shift(1))
    out["REALIZED_VOL_20"] = log_returns.rolling(20, min_periods=20).std() * np.sqrt(252) * 100
    out["VOL_EXPANSION"] = out["ATR_14"] / out["ATR_14"].rolling(20, min_periods=10).mean()
    out["REL_VOLUME"] = out["Volume"] / out["Volume"].rolling(20, min_periods=5).mean()
    out["SUPPORT_20"] = low.rolling(20, min_periods=5).min()
    out["RESISTANCE_20"] = high.rolling(20, min_periods=5).max()
    out["SWING_LOW_10"] = low.shift(1).rolling(10, min_periods=5).min()
    out["SWING_HIGH_10"] = high.shift(1).rolling(10, min_periods=5).max()
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0.0)
    minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0.0)
    atr_wilder = true_range.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean() / atr_wilder.replace(0, np.nan)
    minus_di = 100 * minus_dm.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean() / atr_wilder.replace(0, np.nan)
    dx = (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan) * 100
    out["ADX_14"] = dx.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    out["PLUS_DI_14"], out["MINUS_DI_14"] = plus_di, minus_di
    previous_close_direction = np.sign(close.diff()).fillna(0)
    out["AD_LINE"] = (previous_close_direction * out["Volume"].fillna(0)).cumsum()
    out["AD_SLOPE_10"] = out["AD_LINE"].diff(10)
    out["VOLUME_SPIKE"] = out["REL_VOLUME"] >= 1.5
    out["HIGHER_HIGHS"] = high > high.shift(5)
    out["HIGHER_LOWS"] = low > low.shift(5)
    is_intraday = isinstance(out.index, pd.DatetimeIndex) and (
        out.index.normalize().duplicated().any() or (out.index != out.index.normalize()).any()
    )
    if is_intraday and "Volume" in out and out["Volume"].notna().any():
        typical = (high + low + close) / 3
        session = pd.Series(out.index.date, index=out.index) if isinstance(out.index, pd.DatetimeIndex) else pd.Series(0, index=out.index)
        pv = typical * out["Volume"]
        out["VWAP"] = pv.groupby(session).cumsum() / out["Volume"].groupby(session).cumsum().replace(0, np.nan)
    return out


def latest_snapshot(df: pd.DataFrame) -> dict:
    enriched = calculate_indicators(df)
    if enriched.empty:
        return {}
    row = enriched.iloc[-1]
    close = float(row["Close"])
    sma20 = row.get("SMA_20", np.nan)
    sma50 = row.get("SMA_50", np.nan)
    trend = "Bullish" if close > sma20 > sma50 else "Bearish" if close < sma20 < sma50 else "Mixed"
    return {
        "Price": close,
        "Trend": trend,
        "RSI": row.get("RSI_14"),
        "MACD": row.get("MACD"),
        "MACD Histogram": row.get("MACD_HIST"),
        "SMA20": sma20,
        "SMA50": sma50,
        "SMA200": row.get("SMA_200"),
        "ATR": row.get("ATR_14"),
        "ATR %": row.get("ATR_PERCENT"),
        "ADX": row.get("ADX_14"),
        "Realized Volatility": row.get("REALIZED_VOL_20"),
        "Relative Volume": row.get("REL_VOLUME"),
        "Support": row.get("SUPPORT_20"),
        "Resistance": row.get("RESISTANCE_20"),
    }
