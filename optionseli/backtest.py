from __future__ import annotations

import pandas as pd
import numpy as np

from .directional import assess_direction
from .indicators import calculate_indicators


def underlying_signal_test(prices: pd.DataFrame, holding_days: int = 10, cost_bps: float = 5.0) -> pd.DataFrame:
    """Test lagged underlying trend signals; does not simulate option returns."""
    data = calculate_indicators(prices)
    data["signal"] = (data["Close"] > data["SMA_50"]).astype(int).shift(1).fillna(0)
    future_return = data["Close"].shift(-holding_days) / data["Close"] - 1
    data["test_return"] = data["signal"] * (future_return - cost_bps / 10_000)
    return data.dropna(subset=["SMA_50", "test_return"])


def walk_forward_directional_test(
    prices: pd.DataFrame,
    horizon: int = 5,
    benchmark: pd.DataFrame | None = None,
    cost_bps: float = 5.0,
    minimum_history: int = 220,
) -> pd.DataFrame:
    """Evaluate historical directional signals with strictly point-in-time inputs."""
    rows: list[dict] = []
    ordered = prices.sort_index()
    for position in range(minimum_history, len(ordered) - horizon):
        history = ordered.iloc[: position + 1]
        as_of = history.index[-1]
        benchmark_history = benchmark.loc[:as_of] if benchmark is not None else None
        assessment = assess_direction(history, horizon, benchmark=benchmark_history, enforce_freshness=False)
        regime = assess_direction(benchmark_history, horizon, enforce_freshness=False).classification if benchmark_history is not None and len(benchmark_history) >= minimum_history else "Unavailable"
        current = float(ordered.Close.iloc[position])
        future_path = ordered.Close.iloc[position + 1: position + horizon + 1]
        future_return = float(future_path.iloc[-1] / current - 1)
        bullish = assessment.classification in {"Bullish", "Strongly Bullish"}
        bearish = assessment.classification in {"Bearish", "Strongly Bearish"}
        trade_signal = bullish or bearish
        signed_return = future_return if bullish else -future_return if bearish else 0.0
        adverse = float((future_path.min() / current - 1) if bullish else (future_path.max() / current - 1) if bearish else 0.0)
        correct = (future_return > 0 and bullish) or (future_return < 0 and bearish) if trade_signal else None
        rows.append({
            "as_of": as_of, "horizon": horizon, "classification": assessment.classification,
            "bullish_score": assessment.bullish_score, "bearish_score": assessment.bearish_score,
            "evidence_quality": assessment.evidence_quality, "forward_return": future_return,
            "signed_return_after_cost": signed_return - (cost_bps / 10_000 if trade_signal else 0),
            "correct": correct, "maximum_adverse_movement": adverse,
            "trade_signal": trade_signal,
            "market_regime": regime,
        })
    result = pd.DataFrame(rows)
    if not result.empty:
        split = max(1, int(len(result) * .70))
        result["sample"] = np.where(np.arange(len(result)) < split, "Development", "Out-of-sample")
    return result


def directional_test_summary(results: pd.DataFrame) -> dict[str, float | int]:
    """Return honest sample statistics with a Wilson 95% accuracy interval."""
    if results.empty:
        return {"observations": 0, "trade_signals": 0, "no_trade_frequency": 1.0}
    trades = results[results.trade_signal].copy()
    n = len(trades)
    wins = int(trades.correct.eq(True).sum()) if n else 0
    accuracy = wins / n if n else np.nan
    if n:
        z = 1.96
        denominator = 1 + z * z / n
        center = (accuracy + z * z / (2 * n)) / denominator
        half = z * np.sqrt((accuracy * (1 - accuracy) + z * z / (4 * n)) / n) / denominator
        low, high = max(0.0, center - half), min(1.0, center + half)
    else:
        low = high = np.nan
    out_of_sample = trades[trades["sample"] == "Out-of-sample"] if n else trades
    return {
        "observations": len(results), "trade_signals": n,
        "accuracy": accuracy, "accuracy_ci_low": low, "accuracy_ci_high": high,
        "false_positive_rate": 1 - accuracy if n else np.nan,
        "average_forward_return": float(trades.forward_return.mean()) if n else np.nan,
        "average_signed_return_after_cost": float(trades.signed_return_after_cost.mean()) if n else np.nan,
        "maximum_adverse_movement": float(trades.maximum_adverse_movement.min()) if n else np.nan,
        "no_trade_frequency": float(1 - results.trade_signal.mean()),
        "out_of_sample_observations": int((results["sample"] == "Out-of-sample").sum()),
        "out_of_sample_signals": len(out_of_sample),
        "out_of_sample_accuracy": float(out_of_sample.correct.eq(True).mean()) if len(out_of_sample) else np.nan,
        "out_of_sample_average_after_cost": float(out_of_sample.signed_return_after_cost.mean()) if len(out_of_sample) else np.nan,
    }
