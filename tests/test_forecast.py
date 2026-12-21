from decimal import Decimal
import math

import pytest

from datatalk.forecast import ForecastError, forecast_monthly


@pytest.fixture
def rising():
    return [(f"2024-{month:02d}", month) for month in range(1, 9)]


def test_naive_forecast_and_rolling_holdout_are_independently_checkable(rising):
    result = forecast_monthly(rising, periods=3, method="naive")
    assert result["forecast"] == [
        {"month": "2024-09", "value": 8.0},
        {"month": "2024-10", "value": 8.0},
        {"month": "2024-11", "value": 8.0},
    ]
    backtest = result["backtest"]["naive"]
    assert backtest["mae"] == 1.0
    assert backtest["rmse"] == pytest.approx(1.0)
    assert backtest["points"] == [
        {"month": "2024-07", "actual": 7.0, "predicted": 6.0, "error": 1.0},
        {"month": "2024-08", "actual": 8.0, "predicted": 7.0, "error": 1.0},
    ]
    assert result["selected_method"] == "naive"


def test_moving_average_uses_prior_actuals_in_backtest_and_predictions_in_future(rising):
    result = forecast_monthly(rising, periods=2, method="moving_average")
    assert result["forecast"][0]["value"] == 7.0
    assert result["forecast"][1]["value"] == pytest.approx(22 / 3)
    backtest = result["backtest"]["moving_average"]
    assert [p["predicted"] for p in backtest["points"]] == [5.0, 6.0]
    assert backtest["mae"] == 2.0
    assert backtest["rmse"] == pytest.approx(2.0)


def test_auto_falls_back_to_naive_when_average_is_not_better(rising):
    result = forecast_monthly(rising)
    assert result["requested_method"] == "auto"
    assert result["selected_method"] == "naive"
    constant = [(f"2024-{month:02d}", 10) for month in range(1, 9)]
    assert forecast_monthly(constant)["selected_method"] == "naive"


def test_auto_selects_average_only_when_backtest_mae_is_lower():
    values = [10, 20, 10, 20, 10, 20, 15, 15]
    result = forecast_monthly([(f"2024-{i:02d}", v) for i, v in enumerate(values, 1)])
    assert result["selected_method"] == "moving_average"
    assert result["backtest"]["moving_average"]["mae"] == pytest.approx(5 / 6)
    assert result["backtest"]["naive"]["mae"] == pytest.approx(2.5)


def test_year_boundary_and_zero_values():
    data = [(f"2024-{month:02d}", Decimal("0")) for month in range(5, 13)]
    result = forecast_monthly(data, periods=6, method="moving_average")
    assert [p["month"] for p in result["forecast"]] == [f"2025-{m:02d}" for m in range(1, 7)]
    assert all(p["value"] == 0 for p in result["forecast"])
    assert result["backtest"]["naive"]["rmse"] == 0


@pytest.mark.parametrize("periods", [0, 7, -1, 1.5, True, "3"])
def test_invalid_forecast_periods_are_rejected(rising, periods):
    with pytest.raises(ForecastError, match="1 至 6"):
        forecast_monthly(rising, periods=periods)


@pytest.mark.parametrize("method", ["arima", None, [], 1])
def test_invalid_method_is_rejected(rising, method):
    with pytest.raises(ForecastError, match="预测方法"):
        forecast_monthly(rising, method=method)


@pytest.mark.parametrize("window", [0, -1, 7, 1.2, True])
def test_invalid_window_is_rejected(rising, window):
    with pytest.raises(ForecastError, match="窗口"):
        forecast_monthly(rising, window=window)


@pytest.mark.parametrize("value", [None, "10", True, math.nan, math.inf, -math.inf])
def test_invalid_or_missing_values_are_rejected(rising, value):
    rising[3] = ("2024-04", value)
    with pytest.raises(ForecastError, match="有限数值"):
        forecast_monthly(rising)


def test_missing_duplicate_and_unordered_months_are_rejected(rising):
    for replacement in ("2024-05", "2024-03", "2024-02"):
        invalid = rising.copy()
        invalid[3] = (replacement, 4)
        with pytest.raises(ForecastError, match="连续"):
            forecast_monthly(invalid)


@pytest.mark.parametrize("month", ["2024-1", "2024-13", "0000-01", "2024-01-01", None])
def test_invalid_months_are_rejected(rising, month):
    rising[0] = (month, 1)
    with pytest.raises(ForecastError):
        forecast_monthly(rising)


def test_insufficient_data_and_out_of_range_future_are_rejected(rising):
    with pytest.raises(ForecastError, match="至少需要 8"):
        forecast_monthly(rising[:7])
    with pytest.raises(ForecastError, match="超出"):
        forecast_monthly([(f"9999-{m:02d}", m) for m in range(5, 13)])


def test_no_input_mutation_and_large_numbers_are_safe(rising):
    before = rising.copy()
    forecast_monthly(rising)
    assert rising == before
    high = [(month, 1e308) for month, _ in rising]
    assert forecast_monthly(high, method="moving_average")["forecast"][0]["value"] == pytest.approx(1e308)
    extreme = [(month, 1e308 if i < 6 else -1e308) for i, (month, _) in enumerate(rising)]
    with pytest.raises(ForecastError, match="误差超出"):
        forecast_monthly(extreme)
