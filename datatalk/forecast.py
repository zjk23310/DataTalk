"""Deterministic monthly baseline forecasts for an already aggregated series.

This module does not read datasets, call models, or expose HTTP endpoints.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
import math
from numbers import Real
import re

_MONTH = re.compile(r"([0-9]{4})-(0[1-9]|1[0-2])\Z")
_MIN_PERIODS = 8
_HOLDOUT = 2


class ForecastError(ValueError):
    """Invalid input or an unsafe numeric result in the forecast module."""


def _month_index(value: object) -> int:
    if not isinstance(value, str) or not (match := _MONTH.fullmatch(value)):
        raise ForecastError("月份必须使用 YYYY-MM 格式。")
    year, month = map(int, match.groups())
    if year == 0:
        raise ForecastError("月份年份必须在 0001 至 9999 之间。")
    return (year - 1) * 12 + month - 1


def _month_label(index: int) -> str:
    if index < 0 or index >= 9999 * 12:
        raise ForecastError("预测月份超出 0001-01 至 9999-12 范围。")
    year, month = divmod(index, 12)
    return f"{year + 1:04d}-{month + 1:02d}"


def _number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (Real, Decimal)):
        raise ForecastError("每个周期的值必须是有限数值，不能缺失。")
    try:
        result = float(value)
    except (OverflowError, ValueError):
        raise ForecastError("数值超出计算范围。") from None
    if not math.isfinite(result):
        raise ForecastError("每个周期的值必须是有限数值，不能缺失。")
    return result


def _predict_one(values: list[float], method: str, window: int) -> float:
    if method == "naive":
        return values[-1]
    # Divide before summing to avoid overflowing when a finite mean exists.
    try:
        result = math.fsum(value / window for value in values[-window:])
    except OverflowError:
        raise ForecastError("预测结果超出计算范围。") from None
    if not math.isfinite(result):
        raise ForecastError("预测结果超出计算范围。")
    return result


def _backtest(months: list[int], values: list[float], method: str, window: int) -> dict:
    records = []
    errors = []
    for index in range(len(values) - _HOLDOUT, len(values)):
        predicted = _predict_one(values[:index], method, window)
        error = values[index] - predicted
        if not math.isfinite(error):
            raise ForecastError("回测误差超出计算范围。")
        errors.append(error)
        records.append({"month": _month_label(months[index]), "actual": values[index],
                        "predicted": predicted, "error": error})
    mae = math.fsum(abs(error) / len(errors) for error in errors)
    rmse = math.hypot(*[error / math.sqrt(len(errors)) for error in errors])
    if not math.isfinite(mae) or not math.isfinite(rmse):
        raise ForecastError("回测误差超出计算范围。")
    return {"mae": mae, "rmse": rmse, "points": records}


def forecast_monthly(
    series: Sequence[tuple[str, Real | Decimal]],
    *,
    periods: int = 3,
    method: str = "auto",
    window: int = 3,
) -> dict:
    """Forecast 1–6 months after a chronological continuous monthly series.

    The final two observed months are an expanding-window one-step backtest.
    ``auto`` picks moving average only if its MAE is strictly smaller than the
    naive baseline; ties use naive. Explicit methods are not overridden.
    Multi-step moving averages recursively use prior predictions.
    """
    if isinstance(series, (str, bytes)) or not isinstance(series, Sequence):
        raise ForecastError("序列必须是按月份升序排列的 (月份, 数值) 列表。")
    if len(series) < _MIN_PERIODS:
        raise ForecastError("至少需要 8 个完整连续月份的数据。")
    if type(periods) is not int or not 1 <= periods <= 6:
        raise ForecastError("预测周期数必须是 1 至 6 的整数。")
    if not isinstance(method, str) or method not in {"naive", "moving_average", "auto"}:
        raise ForecastError("预测方法必须是 naive、moving_average 或 auto。")
    if type(window) is not int or not 1 <= window <= len(series) - _HOLDOUT:
        raise ForecastError("移动平均窗口必须为正整数，且不能超过回测初始训练期长度。")

    months, values = [], []
    for item in series:
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            raise ForecastError("每条记录必须包含月份和一个数值。")
        month = _month_index(item[0])
        if months and month != months[-1] + 1:
            raise ForecastError("月份必须升序、连续且不能重复；缺失月份不能自动补零。")
        months.append(month)
        values.append(_number(item[1]))

    # Check all output dates before performing the backtest.
    future_months = [_month_label(months[-1] + offset) for offset in range(1, periods + 1)]
    backtests = {name: _backtest(months, values, name, window) for name in ("naive", "moving_average")}
    selected = method
    if method == "auto":
        selected = "moving_average" if backtests["moving_average"]["mae"] < backtests["naive"]["mae"] else "naive"
    extended = values.copy()
    forecast = []
    for month in future_months:
        value = _predict_one(extended, selected, window)
        extended.append(value)
        forecast.append({"month": month, "value": value})
    return {
        "frequency": "month", "requested_method": method, "selected_method": selected,
        "window": window, "history_count": len(values), "holdout_count": _HOLDOUT,
        "forecast": forecast, "backtest": backtests,
    }
