# 月度预测 HTTP 接口

`POST /api/forecasts/monthly` 基于当前已上传的单个 CSV 计算月度序列与预测。先通过 `POST /api/files` 上传文件，使用返回的 `file_id`；当前文件被新上传文件替换或服务重启后需重新上传。该接口独立于 Agent 和会话，不创建或保存历史消息，也不调用模型。

```json
{
  "file_id": "上传接口返回的文件 ID",
  "date_field": "日期",
  "value_field": "金额",
  "aggregation": "sum",
  "periods": 3,
  "method": "auto",
  "window": 3,
  "confirmed": {
    "complete_months": true,
    "consistent_units": true,
    "all_rows": true
  }
}
```

- `aggregation` 必须为 `sum` 或 `avg`；始终对全表统计，不推断筛选条件或去重。
- `periods` 为 1～6 的整数；`method` 为 `naive`、`moving_average` 或 `auto`。`window` 为正整数，可省略（默认 3），不得超过回测初始训练期长度。
- 三项确认均必须是 JSON 布尔值 `true`：调用方确认月份完整、单位与业务范围一致、接受全表统计。系统只能检查已出现月份之间是否连续，不能证明首尾月份完整或判断单位含义。
- 日期列必须识别为 DATE，数值列必须为数值类型；空日期、空数值、内部缺月及不足 8 个连续月份会报错，不自动补零。

成功时返回 `status: success`、文件来源、字段、统计方式、`scope`、经过校验的 SQL、`monthly_series` 和 `forecast`。`forecast` 含历史期数、预测月和值、选择方法以及两种方法的逐期回测和 MAE/RMSE。高精度汇总值可能是字符串，预测输出使用浮点数。详细算法见 [预测核心](forecast-core.md) 和 [CSV 数据准备](forecast-csv.md)。

未确认口径或数据不满足要求返回 HTTP 400 和 `DataError` 格式；文件失效返回 404；缺少必填字段、无效枚举、非法类型或额外字段返回 422。预测接口不向模型发送数据。上传接口本身会持久化原始文件；预测接口不会增加会话或历史结果。
