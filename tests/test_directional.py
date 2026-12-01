import numpy as np
import pandas as pd

from optionseli.directional import HORIZONS, assess_direction
from optionseli.models import DataMeta


def history(direction: int = 1, periods: int = 280) -> pd.DataFrame:
    index = pd.bdate_range(end=pd.Timestamp.now().normalize(), periods=periods)
    base = np.linspace(100, 180 if direction > 0 else 60, periods)
    wiggle = np.sin(np.arange(periods) / 5) * 0.4
    close = base + wiggle
    return pd.DataFrame({
        "Open": close - direction * .15,
        "High": close + .8,
        "Low": close - .8,
        "Close": close,
        "Volume": np.linspace(1_000_000, 1_500_000, periods),
    }, index=index)


def meta() -> DataMeta:
    return DataMeta("test", pd.Timestamp.now(tz="UTC").isoformat())


def test_each_horizon_produces_its_own_assessment():
    prices = history(1)
    results = [assess_direction(prices, horizon, meta(), history(1)) for horizon in HORIZONS]
    assert [item.horizon for item in results] == list(HORIZONS)
    assert all(item.classification in {"Strongly Bullish", "Bullish", "Neutral / Mixed"} for item in results)
    assert len({tuple(sorted(item.score_breakdown["Trend"].items())) for item in results}) > 1


def test_established_downtrend_is_distinct_from_oversold_reversal_risk():
    prices = history(-1)
    prices.loc[prices.index[-8]:, "Close"] *= np.linspace(1, .82, 8)
    prices.loc[prices.index[-8]:, "Low"] = prices.loc[prices.index[-8]:, "Close"] - 1
    prices.loc[prices.index[-8]:, "High"] = prices.loc[prices.index[-8]:, "Close"] + 1
    result = assess_direction(prices, 5, meta(), history(1))
    assert result.bearish_score > result.bullish_score
    assert "bullish-reversal" in result.reversal_risk
    assert any("oversold" in item.lower() for item in result.conflicts)


def test_insufficient_history_fails_closed():
    result = assess_direction(history(1, 80), 20, meta())
    assert result.classification == "No Trade / Insufficient Evidence"
    assert result.stale


def test_scores_are_bounded_and_described_as_heuristics():
    result = assess_direction(history(1), 5, meta(), history(1))
    assert 0 <= result.bullish_score <= 100
    assert 0 <= result.bearish_score <= 100
    assert "heuristic" in result.summary.lower()
