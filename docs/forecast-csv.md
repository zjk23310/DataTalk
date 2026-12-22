# CSV 月度预测数据准备

> 当前版本仅保留该内部数据准备模块，作为后续深度解析图表入口的复用基础，未接入任何公开入口。它沿用当前已解析文件，因此也适用于已选定的 Excel 工作表。

`forecast_csv_monthly` 为当前上传的单个文件生成月度序列，并调用 [月度预测模块](forecast-core.md)。本阶段不接 Agent、HTTP 或网页，不调用模型。

```python
from pathlib import Path
from datatalk.data_service import upload_csv
from datatalk.forecast_data import forecast_csv_monthly

content = Path("example.csv").read_bytes()
file_info = upload_csv("example.csv", content)
result = forecast_csv_monthly(
    file_info["file_id"], date_field="日期", value_field="数值",
    aggregation="sum", periods=3, method="auto",
)
print(result["monthly_series"])
print(result["forecast"])
```

- `file_id` 必须是当前有效的上传文件 ID；新文件上传后，之前的当前文件 ID 会失效。
- `date_field` 和 `value_field` 必须是该文件的真实列名。首版仅支持识别为 `DATE` 的日期列（CSV 使用 `YYYY-MM-DD`）和数值列。
- `aggregation` 必须显式指定 `sum` 或 `avg`。口径固定为**全表所有记录**，不提供筛选、去重或业务状态推断。若仅需要已完成订单等子集，调用方须先提供符合该口径的数据。
- 月份按日期分组、升序返回；空日期或空数值直接报错。至少 8 个有数据的连续月份，内部缺月不自动补零。缺少起始或末尾月份、月份记录是否覆盖完整自然月，系统无法仅凭数据自动确认，由调用方在使用前确认。
- 预测参数和回测语义见 [月度预测模块](forecast-core.md)；结果为统计外推，不代表准确性保证。高精度月度汇总值可能以字符串保留，预测模块使用浮点数计算，可能有舍入误差。

返回值包括来源、字段名、聚合方式、`scope`（固定 `all_rows`）、经过安全校验的 `sql`、`monthly_series`（月份、汇总值和行数）以及预测模块的 `forecast`。查询通过现有只读策略、超时和资源限制；文件失效、字段不存在、类型不匹配、记录缺失或预测数据不足时抛出带错误码的 `DataError`。
