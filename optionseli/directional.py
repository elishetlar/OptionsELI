from __future__ import annotations

from dataclasses import dataclass
from math import isfinite, sqrt

import numpy as np
import pandas as pd

from .indicators import calculate_indicators
from .models import DataMeta
from .signals import data_is_stale


HORIZONS = (1, 3, 5, 10, 20)
HORIZON_LABELS = {
    1: "Next trading day", 3: "Next 3 trading days", 5: "Next 5 trading days",
    10: "Next 10 trading days", 20: "Next 20 trading days",
}


@dataclass(frozen=True)
class DirectionalAssessment:
    horizon: int
    classification: str
    bullish_score: float
    bearish_score: float
    evidence_quality: float
    trend_strength: str
    reversal_risk: str
    bullish_evidence: tuple[str, ...]
    bearish_evidence: tuple[str, ...]
    conflicts: tuple[str, ...]
    unavailable: tuple[str, ...]
    score_breakdown: dict[str, dict[str, float]]
    support: float | None
    resistance: float | None
    atr: float | None
    expected_move: float | None
    expected_move_source: str
    summary: str
    stale: bool = False


def _number(value: object) -> float | None:
    try:
        number = float(value)
        return number if isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _horizon_profile(horizon: int) -> dict[str, float | int]:
    if horizon not in HORIZONS:
        raise ValueError(f"Unsupported forecast horizon: {horizon}")
    # Short horizons emphasize momentum/fast EMAs; longer horizons emphasize
    # established trend. Each family has a fixed budget to limit double-counting.
    return {
        "lookback": max(10, horizon * 3),
        "trend": 30 + min(10, horizon / 2),
        "momentum": 30 - min(10, horizon / 2),
        "volume": 10, "relative": 10, "levels": 10, "volatility": 10,
    }


def _relative_context(prices: pd.DataFrame, benchmark: pd.DataFrame | None, lookback: int) -> tuple[float | None, float | None, float | None]:
    if benchmark is None or benchmark.empty:
        return None, None, None
    aligned = pd.concat([prices["Close"].rename("asset"), benchmark["Close"].rename("benchmark")], axis=1).dropna()
    if len(aligned) <= lookback:
        return None, None, None
    asset_return = aligned.asset.pct_change(lookback, fill_method=None).iloc[-1]
    benchmark_return = aligned.benchmark.pct_change(lookback, fill_method=None).iloc[-1]
    returns = aligned.pct_change(fill_method=None).dropna().tail(max(60, lookback * 3))
    variance = returns.benchmark.var()
    beta = returns.asset.cov(returns.benchmark) / variance if variance and np.isfinite(variance) else None
    correlation = returns.asset.corr(returns.benchmark)
    return float(asset_return - benchmark_return), _number(beta), _number(correlation)


def assess_direction(
    prices: pd.DataFrame,
    horizon: int = 5,
    meta: DataMeta | None = None,
    benchmark: pd.DataFrame | None = None,
    sector: pd.DataFrame | None = None,
    implied_volatility: float | None = None,
    enforce_freshness: bool = True,
) -> DirectionalAssessment:
    """Build a horizon-specific, explainable heuristic assessment—not a probability."""
    profile = _horizon_profile(horizon)
    required = max(220, int(profile["lookback"]) + 60)
    stale = data_is_stale(prices, meta) if enforce_freshness else False
    if prices.empty or len(prices) < required:
        return DirectionalAssessment(
            horizon, "No Trade / Insufficient Evidence", 0, 0, 0, "Unavailable", "Unknown",
            (), (), (), (f"At least {required} daily observations are required.",), {}, None, None, None,
            None, "Unavailable", "Insufficient verified history for this forecast horizon.", stale=True,
        )

    data = calculate_indicators(prices)
    row = data.iloc[-1]
    close = _number(row.get("Close"))
    atr = _number(row.get("ATR_14"))
    support = _number(row.get("SWING_LOW_10")) or _number(row.get("SUPPORT_20"))
    resistance = _number(row.get("SWING_HIGH_10")) or _number(row.get("RESISTANCE_20"))
    bull_evidence: list[str] = []
    bear_evidence: list[str] = []
    conflicts: list[str] = []
    unavailable: list[str] = []
    breakdown: dict[str, dict[str, float]] = {}

    def group(name: str, bull_fraction: float, bear_fraction: float, detail_bull: str | None = None, detail_bear: str | None = None) -> None:
        budget = float(profile[name])
        bull_points, bear_points = budget * max(0, min(1, bull_fraction)), budget * max(0, min(1, bear_fraction))
        breakdown[name.title()] = {"Bullish": round(bull_points, 1), "Bearish": round(bear_points, 1), "Available": budget}
        if detail_bull and bull_points: bull_evidence.append(detail_bull)
        if detail_bear and bear_points: bear_evidence.append(detail_bear)

    # Trend family: one composite prevents counting every correlated moving average independently.
    fast = [row.get("EMA_9"), row.get("EMA_21"), row.get("EMA_50")]
    slow = [row.get("SMA_20"), row.get("SMA_50"), row.get("SMA_200")]
    if close is None or any(_number(value) is None for value in fast + slow):
        unavailable.append("complete moving-average structure")
        group("trend", 0, 0)
    else:
        averages = [float(value) for value in fast + slow]
        above = sum(close > value for value in averages) / len(averages)
        slope_values = [_number(row.get(f"SMA_{window}_SLOPE_5")) for window in (20, 50, 200)]
        positive_slopes = sum((value or 0) > 0 for value in slope_values) / len(slope_values)
        higher = float(bool(row.get("HIGHER_HIGHS"))) + float(bool(row.get("HIGHER_LOWS")))
        trend_bull = 0.55 * above + 0.25 * positive_slopes + 0.20 * (higher / 2)
        trend_bear = 0.55 * (1 - above) + 0.25 * (1 - positive_slopes) + 0.20 * (1 - higher / 2)
        group("trend", trend_bull, trend_bear,
              f"Price/MA structure and slopes are bullish across {above * 100:.0f}% of tracked averages.",
              f"Price/MA structure and slopes are bearish across {(1-above) * 100:.0f}% of tracked averages.")

    # Momentum family combines MACD, RSI change and horizon-matched ROC.
    rsi, rsi_change = _number(row.get("RSI_14")), _number(row.get("RSI_CHANGE_5"))
    hist, prior_hist = _number(row.get("MACD_HIST")), _number(data["MACD_HIST"].iloc[-min(horizon, 5)-1])
    roc_key = "ROC_5" if horizon <= 5 else "ROC_10" if horizon <= 10 else "ROC_20"
    roc = _number(row.get(roc_key))
    if None in (rsi, rsi_change, hist, prior_hist, roc):
        unavailable.append("complete momentum history")
        group("momentum", 0, 0)
    else:
        momentum_votes = [roc > 0, hist > 0, hist > prior_hist, rsi > 50, rsi_change > 0]
        momentum_bull = sum(momentum_votes) / len(momentum_votes)
        group("momentum", momentum_bull, 1 - momentum_bull,
              f"Momentum has {sum(momentum_votes)}/5 bullish confirmations for the {horizon}-day horizon.",
              f"Momentum has {len(momentum_votes)-sum(momentum_votes)}/5 bearish confirmations for the {horizon}-day horizon.")
        recent = data.tail(20)
        earlier = data.iloc[-40:-20]
        if not earlier.empty:
            if recent.Close.min() < earlier.Close.min() and recent.RSI_14.min() > earlier.RSI_14.min():
                conflicts.append("Objective 20-session bullish divergence: price made a lower low while RSI made a higher low.")
            if recent.Close.max() > earlier.Close.max() and recent.RSI_14.max() < earlier.RSI_14.max():
                conflicts.append("Objective 20-session bearish divergence: price made a higher high while RSI made a lower high.")

    ad_slope, relative_volume = _number(row.get("AD_SLOPE_10")), _number(row.get("REL_VOLUME"))
    recent_return = _number(data["Close"].pct_change(max(1, min(horizon, 5)), fill_method=None).iloc[-1])
    if None in (ad_slope, relative_volume, recent_return):
        unavailable.append("volume confirmation")
        group("volume", 0, 0)
    else:
        volume_direction = 0.5 if relative_volume < 0.8 else float((recent_return > 0 and ad_slope > 0) or (recent_return > 0 and relative_volume >= 1.5))
        bearish_volume = 0.5 if relative_volume < 0.8 else float((recent_return < 0 and ad_slope < 0) or (recent_return < 0 and relative_volume >= 1.5))
        group("volume", volume_direction, bearish_volume,
              f"Volume confirms accumulation (relative volume {relative_volume:.2f}x).",
              f"Volume confirms distribution (relative volume {relative_volume:.2f}x).")

    relative_strength, beta, correlation = _relative_context(prices, benchmark, int(profile["lookback"]))
    sector_strength, _, _ = _relative_context(prices, sector, int(profile["lookback"]))
    if relative_strength is None:
        unavailable.append("benchmark relative strength, beta and correlation")
        group("relative", 0, 0)
    else:
        relative_votes = [relative_strength > 0]
        if sector_strength is not None:
            relative_votes.append(sector_strength > 0)
        else:
            unavailable.append("sector ETF relative strength")
        relative_bull = sum(relative_votes) / len(relative_votes)
        group("relative", relative_bull, 1 - relative_bull,
              f"Relative strength has {sum(relative_votes)}/{len(relative_votes)} bullish benchmark/sector confirmations.",
              f"Relative strength has {len(relative_votes)-sum(relative_votes)}/{len(relative_votes)} bearish benchmark/sector confirmations.")
        if beta is not None and correlation is not None:
            conflicts.append(f"Benchmark beta {beta:.2f}; correlation {correlation:.2f} (context, not directional proof).")
    unavailable.append("verified market breadth")

    if None in (close, atr, support, resistance) or not atr:
        unavailable.append("ATR-normalized support/resistance")
        group("levels", 0, 0)
    else:
        support_room, resistance_room = (close - support) / atr, (resistance - close) / atr
        total_room = max(0.1, support_room + resistance_room)
        group("levels", min(1, support_room / total_room), min(1, resistance_room / total_room),
              f"Support is {support_room:.2f} ATR below price.", f"Resistance is {resistance_room:.2f} ATR above price.")

    realized_vol, vol_expansion = _number(row.get("REALIZED_VOL_20")), _number(row.get("VOL_EXPANSION"))
    if realized_vol is None or vol_expansion is None:
        unavailable.append("realized volatility regime")
        group("volatility", 0, 0)
    else:
        # Volatility is primarily a confidence/risk input, not inherently directional.
        group("volatility", 0.5, 0.5)
        if vol_expansion >= 1.2: conflicts.append(f"ATR is expanding ({vol_expansion:.2f}x), increasing two-sided risk.")

    available_points = sum(values["Available"] for values in breakdown.values() if values["Bullish"] or values["Bearish"])
    total_budget = sum(float(profile[name]) for name in ("trend", "momentum", "volume", "relative", "levels", "volatility"))
    quality = round(available_points / total_budget * 100, 1)
    raw_bull = sum(values["Bullish"] for values in breakdown.values())
    raw_bear = sum(values["Bearish"] for values in breakdown.values())
    bullish = round(raw_bull / max(1, available_points) * 100, 1)
    bearish = round(raw_bear / max(1, available_points) * 100, 1)

    adx = _number(row.get("ADX_14"))
    trend_strength = "Strong" if adx is not None and adx >= 25 else "Developing" if adx is not None and adx >= 18 else "Weak / Range-like"
    oversold = rsi is not None and rsi <= 32
    overbought = rsi is not None and rsi >= 68
    reversal_risk = "High bullish-reversal risk" if bearish > bullish and oversold else "High bearish-reversal risk" if bullish > bearish and overbought else "Moderate" if oversold or overbought else "Normal"
    if oversold and bearish > bullish:
        conflicts.append("Established bearish evidence is paired with oversold RSI; a bullish snapback is possible.")
    if overbought and bullish > bearish:
        conflicts.append("Established bullish evidence is paired with overbought RSI; a bearish pullback is possible.")

    if stale or quality < 60:
        classification = "No Trade / Insufficient Evidence"
    elif bullish >= 70 and bullish - bearish >= 25:
        classification = "Strongly Bullish"
    elif bearish >= 70 and bearish - bullish >= 25:
        classification = "Strongly Bearish"
    elif bullish >= 58 and bullish - bearish >= 15:
        classification = "Bullish"
    elif bearish >= 58 and bearish - bullish >= 15:
        classification = "Bearish"
    else:
        classification = "Neutral / Mixed"

    volatility_input = implied_volatility if implied_volatility is not None and implied_volatility > 0 else (realized_vol / 100 if realized_vol else None)
    expected_move = close * volatility_input * sqrt(horizon / 252) if close and volatility_input else None
    expected_source = "Options IV model estimate" if implied_volatility is not None and implied_volatility > 0 else "Realized-volatility model estimate" if expected_move else "Unavailable"
    bias = "bullish" if bullish > bearish else "bearish" if bearish > bullish else "mixed"
    caution = f" {reversal_risk}." if reversal_risk != "Normal" else ""
    summary = (
        f"{classification} over the next {horizon} trading day{'s' if horizon != 1 else ''}. "
        f"The evidence has a {bias} bias with {trend_strength.lower()} trend strength.{caution} "
        "Scores are heuristic evidence summaries, not calibrated probabilities."
    )
    return DirectionalAssessment(
        horizon, classification, bullish, bearish, quality, trend_strength, reversal_risk,
        tuple(bull_evidence), tuple(bear_evidence), tuple(conflicts), tuple(unavailable), breakdown,
        support, resistance, atr, round(expected_move, 2) if expected_move else None, expected_source, summary, stale,
    )
