# Agent 工具执行器（最小版本）

## 当前进度

`datatalk.agent_executor.execute_plan(file_id, plan)` 已实现最小执行器：在当前单个 CSV 上执行 `filter`、`aggregate`、`sort`、`limit` 的有序组合。

**暂不支持 `calculate_duration`、时间差、多表、预测和 HTTP 接口；未接入 `/api/questions`，现有销售问答流程不变。**

## 调用方式

```python
from datatalk.agent_executor import execute_plan

result = execute_plan(file_id, plan)
```

`plan` 是 `agent_planner.plan_analysis` 返回的 `ready` 计划；可带 `confirmed` 字段，但当前执行器只允许非时间差工具组合，因此不使用确认值。执行前会重新：

1. 读取当前文件 schema，文件不存在或已失效时返回 404；
2. 调用 `validate_plan` 重新校验工具、字段、类型、参数、步骤顺序与数量上限；
3. 仅根据校验后的结构化计划生成 SQL，不接受模型提供的 SQL 文本；
4. 通过 `data_service.execute_query` 复用现有 DuckDB 只读安全检查，以及超时、行数、结果大小和内存限制。

## 支持范围

| 工具 | 执行语义 |
| --- | --- |
| `filter` | 字段、`operator`（`eq/ne/gt/gte/lt/lte`）、`value`；多个 `filter` 用 `AND` 连接 |
| `aggregate` | 有且仅有一个；`sum/avg/count`，最多 3 个分组列；`count` 统计该字段的非空行数；输出分组列和 `value` |
| `sort` | 按聚合后的分组列或 `value` 排序，方向 `asc/desc` |
| `limit` | 限制返回行数，1 至 100，只能作为最后一步 |

可执行工具顺序：筛选 → 聚合 → 排序 → 限制数量，总步数不超过 5。聚合后只能引用分组列和 `value`。所有字段必须存在于当前文件 schema，筛选值须为标量并会按 SQL 字面量安全转义。

## 返回与错误

成功时返回：

```json
{
  "status": "success",
  "columns": ["商品类别", "value"],
  "rows": [["食品", 650], ["家居", 532]],
  "source": "sample_sales.csv",
  "sql": "SELECT \"商品类别\", SUM(\"订单金额\") AS \"value\" FROM \"sales\" ...",
  "message": ""
}
```

失败时抛出 `DataError`，包含受控错误码和中文说明，例如：

- `INVALID_ARGUMENT`：计划、字段、参数、工具或文件 ID 不合法；
- `NOT_SUPPORTED`：计划包含当前执行器不支持的工具（如 `calculate_duration`）；
- `RESOURCE_EXCEEDED`：超过行数、结果大小或内存限制；
- `TIMEOUT`：查询超时；
- `POLICY_DENIED`：生成的 SQL 未通过现有只读安全检查；
- `EXECUTION_ERROR`：查询执行失败，错误信息不包含原始数据值。

## 示例

```python
plan = {
    "status": "ready",
    "steps": [
        {"tool": "filter", "arguments": {"field": "订单状态", "operator": "eq", "value": "已完成"}},
        {"tool": "aggregate", "arguments": {
            "measure": "订单金额", "operation": "sum",
            "group_by": ["商品类别"], "measure_kind": "other",
        }},
        {"tool": "sort", "arguments": {"field": "value", "direction": "desc"}},
        {"tool": "limit", "arguments": {"count": 2}},
    ],
}
result = execute_plan(file_id, plan)
```

样本数据下的结果为 `columns=["商品类别", "value"]`、`rows=[["食品", 650], ["家居", 532]]`，来源为当前上传文件名。

## 验证

```powershell
.venv\Scripts\python.exe -m pytest -q tests\test_agent_executor.py
```

覆盖正常组合、多个筛选与 `count/avg`、带 `confirmed` 的计划、非法字段、非法工具和额外 SQL、时间差工具拒绝、`limit` 边界、结果行数限制及失效文件 ID。
