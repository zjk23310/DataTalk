# 月度预测计算模块

> 当前版本仅保留该内部计算模块，作为后续深度解析图表入口的复用基础，未接入任何公开入口。

`datatalk.forecast.forecast_monthly` 是独立的确定性计算函数。本阶段不读取 CSV、不调用模型，也未接入 Agent、HTTP 或网页。调用者必须先确认指标、单位、业务范围，以及历史月份均为完整周期。

```python
from datatalk.forecast import forecast_monthly

series = [(f"2024-{month:02d}", month) for month in range(1, 9)]
result = forecast_monthly(series, periods=3, method="auto", window=3)
print(result["selected_method"])  # naive
print(result["forecast"])
# [{'month': '2024-09', 'value': 8.0}, ...]
print(result["backtest"]["naive"]["mae"])  # 1.0
```

输入为按时间升序的 `(YYYY-MM, 数值)` 序列，至少 8 个月；跨年必须连续，重复、缺月或无效月份都会抛出 `ForecastError`，不会自动补零。值接受整数、浮点数或 `Decimal`，必须有限且非空，不接受布尔值或数字字符串。输出为浮点数，可能有浮点舍入误差；月份范围为 `0001-01` 至 `9999-12`。

- `periods`：1 至 6 的整数，默认 3；预测从最后一个输入月份的下个月开始。
- `method`：`naive` 使用最新一期；`moving_average` 使用最近 `window` 期的均值；`auto` 比较回测 MAE，移动平均严格更好才选它，否则选朴素法。显式指定的方法不自动切换。
- `window`：移动平均窗口，默认 3；必须为正整数且不超过初始训练期长度。多步预测递归使用前面生成的预测值。
- 固定最后 2 个月为留出期：每次用该月之前所有真实历史做一步预测，第二次可使用第一个留出月的真实值。返回两个方法的每期预测、实际值、误差（实际减预测）、MAE 和 RMSE。计算不使用 MAPE，因此真实值为零不产生除零问题。

返回值包含 `frequency`、请求方法 `requested_method`、实际方法 `selected_method`、`window`、`history_count`、`holdout_count`、未来各月 `forecast` 以及两个方法的 `backtest`。`auto` 的方法选择和误差只基于这两个留出月，不代表未来精度保证；这里不计算预测区间，也不判断因果关系。
