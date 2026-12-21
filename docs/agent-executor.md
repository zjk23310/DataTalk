# Agent 工具执行器（最小版本）

## 当前进度

`datatalk.agent_executor.execute_plan(file_id, plan)` 已在当前单个 CSV 上支持：

- `filter`、`aggregate`、`sort`、`limit` 组合；
- `calculate_duration`，用于“计算时间差 → 分组汇总 → 排序”的单表流程。

`calculate_duration` 使用用户确认的 `timezone`、`cross_day`、`overlap` 和 `unit`；缺少或无效确认时在执行查询前拒绝。**执行器本身不处理 HTTP；最小后端流程由 `datatalk.agent_api` 通过 `POST /api/agent/questions` 调用执行器（见 [接口草案](api-draft.md)），旧 `/api/questions` 不变。仍未实现多表、预测和任意代码执行。**

## 调用方式

```python
from datatalk.agent_executor import execute_plan

result = execute_plan(file_id, plan)
```

`plan` 是 `agent_planner.plan_analysis` 返回的 `ready` 计划。包含 `calculate_duration` 时，计划必须带有全部四项确认：

```python
"confirmed": {
    "timezone": "Asia/Shanghai",  # UTC / Asia/Shanghai
    "cross_day": "split",         # split 按自然日拆分 / start_day 全部计入开始日期
    "overlap": "separate",        # separate 分别累计 / union 合并重叠区间
    "unit": "minutes",            # seconds / minutes / hours
}
```

执行前会重新：

1. 读取当前文件 schema，文件不存在或已失效时返回 404；
2. 调用 `validate_plan` 重新校验工具、字段、类型、参数、步骤顺序与数量上限；
3. 校验时长确认项；缺少必要确认或值非法时不生成 SQL、不执行查询；
4. 仅根据校验后的结构化计划生成 SQL，不接受模型提供的 SQL 文本；
5. 通过 `data_service.execute_query` 复用现有 DuckDB 只读安全检查，以及超时、行数、结果大小和内存限制。

## 支持范围

| 工具 | 执行语义 |
| --- | --- |
| `filter` | 字段、`operator`（`eq/ne/gt/gte/lt/lte`）、`value`；多个 `filter` 用 `AND` 连接 |
| `calculate_duration` | 输入 `start`、`end`；输出 `duration_seconds`（秒）和 `duration_date`（DATE，时长归属日期） |
| `aggregate` | 有且仅有一个；`sum/avg/count`，最多 3 个分组列；`count` 统计该字段的非空行数；输出分组列和 `value` |
| `sort` | 按聚合后的分组列或 `value` 排序，方向 `asc/desc` |
| `limit` | 限制返回行数，1 至 100，只能作为最后一步 |

可执行顺序：筛选 → 计算时长 → 聚合 → 排序 → 限制数量，总步数不超过 5。聚合后只能引用分组列和 `value`。

包含 `calculate_duration` 时，`aggregate` 的 `measure` 必须是 `duration_seconds`；暂不支持按 `duration_seconds` 分组。

## 时间口径与语义

### 时间输入与时区

- `DATE` 列按所选时区的本地零点处理；`TIMESTAMP` 列按所选时区的本地墙钟时间处理。
- `VARCHAR` 列只接受无时区的 `YYYY-MM-DD` 或 `YYYY-MM-DD HH:MM[:SS[.小数秒]]`，日期与时间之间也可用 `T`/`t`。带 `Z/z`、`±HH:MM`、`UTC`、`GMT`、`Asia/Shanghai` 等时区信息的文本会跳过并单独报告；其他不符合格式或无法解析的值按无效时间跳过。不会忽略时区信息后计算。
- 当前仅支持 `UTC` 与 `Asia/Shanghai`，两者均无夏令时。时长按所选时区转换为绝对时间后计算，跨天边界按所选时区的本地日期划分。
- `duration_seconds` 为内部规范单位（秒）。`unit` 只影响聚合后的 `sum`/`avg` 输出：`minutes` 除以 60，`hours` 除以 3600；`seconds` 不换算；`count` 不换算。
- 已有时长列的 `sum`/`avg` 必须分别确认 `input_unit`（原始数据单位）与 `output_unit`（展示单位），可选秒/分/小时。执行器按已确认单位换算，响应 `unit` 为输出单位；`count` 返回非空记录数，不换算且不附时长单位。已有时长列的重叠、混合单位和异常值不会自动识别，调用前须确保口径一致。

### 跨天记录

- `cross_day=start_day`：整条记录的时长归入开始日期，`duration_date` 为开始日期。
- `cross_day=split`：在所选时区的每个本地零点切分记录，每个自然日一段，`duration_date` 为片段开始日期。结束时间恰为零点的记录不会额外产生零长度次日片段；零时长记录（开始等于结束）保留一条 0 秒记录。
- 若聚合不按 `duration_date` 分组，拆分片段会按所选分组重新汇总；需要按日结果时必须对 `duration_date` 分组。

### 重叠记录

- `overlap=separate`：每条记录（跨天时为每个日片段）分别累计。
- `overlap=union`：在同一聚合分组维度内合并重叠区间，重叠部分只计一次；相邻但不重叠的区间不合并（总时长相同）。不同分组之间的重叠不互相合并。
- `union` 的合并发生在最终 `aggregate` 的 `group_by` 维度内。例如按 `应用` 分组时分别合并各应用的重叠；同时按 `duration_date` 和 `应用` 分组时按“日期 + 应用”分别合并。若按开始时间等过细字段分组，重叠记录可能落在不同分组而不合并。
- `count` 统计拆分后的片段数或合并后的区间数；`avg` 对同样的片段/区间求平均。

### 异常记录

- 开始或结束带时区偏移或时区名称（如 `Z/z`、`+08:00`、`UTC`、`Asia/Shanghai`）：跳过整条记录，并在 `message` 中单独报告“带时区信息的时间记录”。
- 开始或结束为空值、空字符串或无法解析：跳过整条记录，并在结果的 `message` 中报告数量。
- 结束时间早于开始时间：跳过整条记录，并在 `message` 中报告数量。
- 每条记录只计入一类：先判断带时区偏移，再判断空值/无法解析，最后判断结束早于开始，不会重复计数。
- 开始时间等于结束时间：视为有效的 0 秒记录；`cross_day=split` 时只生成一条该日期的 0 秒片段；`overlap=union` 时若落在同组其他区间内会被合并，不再单独成行。
- 跨天拆分后的行数、查询时间、内存和结果大小仍受现有资源限制约束；异常长的区间可能触发 `RESOURCE_EXCEEDED` 或 `TIMEOUT`。

## 返回与错误

成功时返回：

```json
{
  "status": "success",
  "columns": ["duration_date", "value"],
  "rows": [["2026-01-01", 150.0], ["2026-01-02", 30.0]],
  "source": "sample_time.csv",
  "sql": "WITH ... SELECT ...",
  "message": ""
}
```

存在被跳过的记录时，`message` 会包含统计，例如：

```text
已跳过 3 条空值或无法解析的时间记录、1 条结束早于开始的记录。
```

如果包含带偏移文本，偏移统计会出现在最前面：

```text
已跳过 6 条带时区信息的时间记录、2 条空值或无法解析的时间记录、1 条结束早于开始的记录。
```

失败时抛出 `DataError`，包含受控错误码和中文说明：

- `INVALID_ARGUMENT`：计划、字段、参数、工具、文件 ID 或时长确认不合法；
- `NOT_SUPPORTED`：当前执行器不支持的组合，例如按 `duration_seconds` 分组；
- `RESOURCE_EXCEEDED`：超过行数、结果大小或内存限制；
- `TIMEOUT`：查询超时；
- `POLICY_DENIED`：生成的 SQL 未通过现有只读安全检查；
- `EXECUTION_ERROR`：查询执行失败，错误信息不包含原始数据值。

## 示例

```python
plan = {
    "status": "ready",
    "steps": [
        {"tool": "filter", "arguments": {
            "field": "应用", "operator": "eq", "value": "浏览器",
        }},
        {"tool": "calculate_duration", "arguments": {
            "start": "开始时间", "end": "结束时间",
        }},
        {"tool": "aggregate", "arguments": {
            "measure": "duration_seconds", "operation": "sum",
            "group_by": ["duration_date"], "measure_kind": "duration",
        }},
        {"tool": "sort", "arguments": {
            "field": "duration_date", "direction": "asc",
        }},
    ],
    "confirmed": {
        "timezone": "Asia/Shanghai", "cross_day": "split",
        "overlap": "union", "unit": "minutes",
    },
}
result = execute_plan(file_id, plan)
```

用 [sample_time.csv](../data/sample_time.csv) 按应用筛选“浏览器”时，`split + union + minutes` 会得到 2026-01-01 的 150 分钟和 2026-01-02 的 30 分钟。

## 暂不支持与已知限制

- 多表比较、预测和任意代码执行；
- 前端；本执行器不负责 SQLite 历史记录和持久化会话（见 [历史会话](history-sessions.md)；旧 `/api/agent/questions` 的澄清状态仍在单进程内存中）；
- `UTC`、`Asia/Shanghai` 之外的时区，夏令时，以及按偏移换算时区；带偏移文本会被识别并跳过，而不是换算；
- 按计算出的 `duration_seconds` 分组；
- 跨天拆分只支持按自然日边界，不支持自定义一天起点；
- 查询失败后的自动修复。

## 验证

```powershell
.venv\Scripts\python.exe -m pytest -q tests\test_agent_duration.py
```

测试覆盖正常计算、`filter → calculate_duration → aggregate → sort`、跨天拆分与 `start_day`、重叠 `separate/union`、秒/分/小时换算、Z/正负偏移与混合输入、空值/无效时间/结束早于开始、缺少或无效确认、非法字段、资源限制和 DATE 列。
