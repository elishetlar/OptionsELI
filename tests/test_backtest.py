import numpy as np
import pandas as pd

from optionseli.backtest import directional_test_summary, walk_forward_directional_test


def prices(periods=250):
    index = pd.bdate_range("2024-01-02", periods=periods)
    close = np.linspace(100, 150, periods) + np.sin(np.arange(periods) / 8)
    return pd.DataFrame({"Open": close, "High": close + 1, "Low": close - 1, "Close": close, "Volume": 1_000_000}, index=index)


def test_walk_forward_uses_only_prior_history_and_future_outcomes():
    data = prices()
    result = walk_forward_directional_test(data, horizon=5, minimum_history=220)
    assert not result.empty
    first = result.iloc[0]
    assert first.as_of == data.index[220]
    expected = data.Close.iloc[225] / data.Close.iloc[220] - 1
    assert first.forward_return == expected
    assert set(result["sample"]) == {"Development", "Out-of-sample"}


def test_directional_summary_reports_samples_and_confidence_interval():
    result = walk_forward_directional_test(prices(), horizon=3, minimum_history=220)
    summary = directional_test_summary(result)
    assert summary["observations"] == len(result)
    assert summary["out_of_sample_observations"] > 0
    assert "out_of_sample_accuracy" in summary
    assert "market_regime" in result
    if summary["trade_signals"]:
        assert 0 <= summary["accuracy_ci_low"] <= summary["accuracy_ci_high"] <= 1
