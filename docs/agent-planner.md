# A 与 B 的通用数据分析工具接口草案

## 当前进度

`datatalk.agent_planner.plan_analysis` 根据问题和 `TableSchema` 让模型提出最多五步有序计划，并校验工具、字段、类型、步骤顺序与参数；需要时返回澄清。规划器只输出计划、不读取 CSV；执行由 `datatalk.agent_executor.execute_plan` 实现，已支持单表明细 `select`，以及 `filter`、`calculate_duration`（时间差）、`aggregate`、`sum_product`、`multi_aggregate`、`sort` 和 `limit`；`aggregate` 支持 `sum/avg/count/max/min/distinct_count`，详见 [执行器接口](agent-executor.md)。历史会话入口可向计划器传入一个服务端构建的紧凑 `context`，用于会话级连续追问；旧 `/api/agent/questions` 不传上下文。**两者已由 `datatalk.agent_api` 通过 `POST /api/agent/questions` 串联接入（见 [接口草案](api-draft.md)）；旧 `/api/questions` 保持不变，也未实现多表比较或预测。**

仅发送用户问题、表名和字段名/类型；历史会话连续追问时额外发送一个选中上下文的紧凑摘要（上一轮问题、计划、筛选和已确认口径，以及可选的单个结果值 `result_reference`）。不发送 CSV 行、完整查询结果或全部历史消息；问题和字段名本身也可能敏感。模型结果是建议，即使计划通过校验也不能证明数据含义或最终结果正确。

## 通用工具及数据流

日期派生示例为 `{"tool":"derive","arguments":{"name":"日期类型","field":"开始时间","operator":"weekday_type"}}`。year 为年份，month 为 YYYY-MM，weekday 从周一 1 到周日 7，weekday_type 区分周一至周五和周末，不含节假日调休，hour 为 0 至 23。按本地日历提取，原始日期为空、无效、带时区或缺少所需小时信息时提示修正。起止时长分析先做 calculate_duration，再从 duration_date 派生，按已确认的跨天和重叠规则统计。时长仍沿用原有无效行报告。

筛选后可加入一次 `derive`，再接明细或普通聚合、排序和数量限制，仍最多五步。比如先生成 `{"tool":"derive","arguments":{"name":"毛利","operator":"subtract","left":"收入","right":"成本"}}`，再按门店汇总毛利。支持两个不同数值列的 add、subtract、multiply、divide。临时列只在本次查询中有效，不覆盖原列。空输入和除零产生 NULL，除法使用 DuckDB 浮点结果。聚合忽略空值，逐行比值的平均与合计之比含义不同。用户核对公式、原始单位和范围后选择 confirm 或 cancel，旧 sum_product 仍可重放。

同一套能力可用于销售、时间等表。每个计划从 `select`、`aggregate`、`sum_product` 和 `multi_aggregate` 中选择一种结果。

- 明细：筛选 → 选择字段 → 可选排序 → 可选限制数量；不能使用 `calculate_duration` 或 `aggregate`。
- 聚合：筛选 → 可选计算时长 → 聚合 → 可选排序 → 可选限制数量；不能使用 `select`。
- 乘积合计或多指标汇总可带前置筛选。用户确认字段、运算及筛选范围后执行，不能再追加其他步骤。

总步数不超过 5。

| 工具 | 输入参数 | 输出语义 |
| --- | --- | --- |
| `filter` | `field`, `operator`（`eq/ne/gt/gte/lt/lte`）, `value` | 保留列，只保留符合条件的行；筛选值须出现在用户原问题、可信上下文的同字段已有筛选，或服务端 `result_reference` 中 |
| `select` | `fields`（1–20 个不重复真实列） | 明细查询的输出字段；输出字段空间只保留所选列 |
| `calculate_duration` | `start`, `end` | 新增数值列 `duration_seconds` 和日期列 `duration_date`，起止列不同且不能与已有列冲突；需要时区、跨天、重叠和展示单位确认 |
| `aggregate` | `measure`, `operation`（`sum/avg/count/max/min/distinct_count`）, `group_by`, `measure_kind`（`duration/other`） | 最多 3 个分组列和 `value` 列；`count` 统计该字段非空记录数，`distinct_count` 统计该字段非空且去重后的值数；`max/min` 只接受数值或日期字段 |
| `sum_product` | `left`, `right`, `group_by` | 两个不同数值字段逐行相乘后求和，支持零个或一个分组列 |
| `multi_aggregate` | `metrics` 为 2 到 3 个 `{measure, operation}` 对象 | 同一范围内独立聚合，按指标顺序返回一行。操作与 `aggregate` 一致，使用原始单位 |
| `sort` | `field`, `direction`（`asc/desc`） | 按当前可用字段排序；空值排在最后，并列时按其余选择字段或分组字段升序稳定处理 |
| `limit` | `count`（整数 1–100） | 限制返回行数，只能作为最后一步；仍返回前 N 行，不额外展开并列项 |

分组后的字段空间只保留分组列和 `value`，后续不能引用已消失的原始列。`duration_seconds` 是内部规范单位；执行器按确认的 `unit` 换算 `sum/avg/max/min` 的聚合结果，`count/distinct_count` 不做单位换算。`measure_kind` 用于提示是否需要确认时长单位，不能将模型判断当作事实。

示例计划：

```json
{
  "status": "ready",
  "steps": [
    {"tool": "filter", "arguments": {"field": "应用名称", "operator": "eq", "value": "浏览器"}},
    {"tool": "aggregate", "arguments": {"measure": "使用时长", "operation": "sum", "group_by": ["日期"], "measure_kind": "duration"}},
    {"tool": "sort", "arguments": {"field": "value", "direction": "desc"}},
    {"tool": "limit", "arguments": {"count": 5}}
  ],
  "confirmed": {"input_unit": "minutes", "output_unit": "hours"}
}
```

明细查询示例（不强制聚合）：

```json
{
  "status": "ready",
  "steps": [
    {"tool": "select", "arguments": {"fields": ["日期", "温度"]}},
    {"tool": "sort", "arguments": {"field": "温度", "direction": "desc"}},
    {"tool": "limit", "arguments": {"count": 10}}
  ]
}
```

去重计数示例：

```json
{
  "status": "ready",
  "steps": [
    {"tool": "filter", "arguments": {"field": "成绩", "operator": "gte", "value": 60}},
    {"tool": "aggregate", "arguments": {"measure": "学号", "operation": "distinct_count", "group_by": [], "measure_kind": "other"}}
  ]
}
```

另一种表只有开始和结束时间时，计划先 `calculate_duration`，再聚合 `duration_seconds`；需要按日拆分时对 `duration_date` 分组，可继续排序。没有对应原始列、错误类型、未知工具、额外参数、超长计划、非法顺序和聚合后的消失字段都被拒绝。

明细查询要求至少一个 `select` 字段，且不能与 `aggregate` 或 `calculate_duration` 组合；聚合查询要求 `sum/avg` 使用数值字段，`max/min` 使用数值或日期字段，文本字段不会推断自然顺序。`count` 与 `distinct_count` 分别统计非空记录数和去重后的非空值数。问“人数/多少种/去重”时，规划器要求使用 `distinct_count`，并在问题缺少可唯一标识个体或类别的字段时由模型返回 `unsupported` 说明缺少的信息。问“最高的 N 天/日期”时优先按日期字段分组取 `max/min`，避免把记录数当作天数。

历史会话中的筛选值来源由服务端区分当前问题、继承上下文和服务端解析的结果值；模型不能凭自身知识新增筛选值。当前仍未实现别名归一、完整日期范围推断和任意历史确认值的引用。

## A 与 B 的接口分工

**A：计划与澄清。**接收授权数据集的 `TableSchema` 和问题，调用模型选择工具；对名称、参数、列类型、顺序及资源边界做静态校验。已知时间场景先请求单位、时区、跨天和重叠等选择；无法判断时不应猜。输出计划和确认口径，不执行文件读取或 SQL。

**B：授权与执行。**提供已授权数据集及准确 schema；接收绑定用户、文件版本、问题与澄清状态的计划，在执行前独立重新验证白名单、参数、字段与权限；使用受控入口计算，限制时间、内存、结果大小并返回稳定错误。SQL 必须经过现有只读安全校验，不能直接拼接模型文本，也不能把客户端计划当作授权。

调用形式已按最小版本落地为 `datatalk.agent_executor.execute_plan(file_id, plan, question=None)`，目前支持当前单个文件的 `filter`、`select`、`calculate_duration`、`aggregate`、`sum_product`、`multi_aggregate`、`sort`、`limit`。执行器本身不处理 HTTP，由 `datatalk.agent_api` 通过 `POST /api/agent/questions` 对外提供最小流程（见 [接口草案](api-draft.md)），不含多表或预测，详见 [执行器接口](agent-executor.md)。`question` 可选，官方 HTTP/历史会话入口会传入原问题，用于核对“按天 Top N”与记录数是否可能混淆。成功返回 `status`、`columns`、`rows`、`source`、`sql` 和 `message`；失败时抛出带受控错误码和中文说明的 `DataError`。数值类型、单位、空值、排序、溢出和脱敏规则仍需在后续扩展前共同冻结。

对起止时间，当前执行器已实现确认时区、跨天拆分、重叠合并、单位换算，以及带时区偏移文本、非法时间、空值和结束早于开始的识别、跳过与报告，具体规则见 [执行器接口](agent-executor.md)。`union` 按最终聚合分组维度合并重叠区间，不同分组之间不合并。已有时长列的记录粒度、重复和重叠仍需确认，不能直接称为不重复的总活跃时间。

## 澄清与状态安全

使用已有时长列做求和、均值、最大值或最小值时，基于字段/问题的有限提示和 `measure_kind` 分别请求 `input_unit`（原始单位）和 `output_unit`（输出单位），不能保证覆盖所有表达；`count/distinct_count` 不询问单位。起止时间按顺序确认 `timezone`、`cross_day`、`overlap` 和 `unit`（输出单位）；时区当前仅 UTC 与 Asia/Shanghai。

澄清时返回的 `pending_plan` 是内部状态，服务端应绑定同一用户、文件版本、原问题与会话并设置过期，**不能相信客户端提交的计划或确认状态**。再次调用 `plan_analysis` 时传入服务端保存的 `pending_plan` 和用户实际选择的 `confirmed`；每次重新检查计划。历史会话还会传入该轮绑定的 `context`：与当前时长字段/指标匹配的已确认输入/输出单位或时区/跨天/重叠/单位会复用，问题明确改变单位时覆盖对应项，不再重复询问。当前最小 HTTP 接口 `POST /api/agent/questions` 在单进程内存中保存这些状态，令牌 15 分钟过期；尚未实现持久化、多用户身份隔离和跨进程状态；历史会话的澄清状态持久化在 SQLite。

## 本地调用

```python
from datatalk.agent_planner import plan_analysis
from datatalk.sql_generator import Column, TableSchema
from datatalk.config import load_config

config = load_config()
schema = TableSchema("sales", (
    Column("日期", "DATE"), Column("应用名称", "VARCHAR"), Column("使用时长", "INTEGER"),
))
kwargs = dict(endpoint=config["DATATALK_LLM_ENDPOINT"], model=config["DATATALK_LLM_MODEL"],
              api_key=config["DATATALK_LLM_API_KEY"])
first = plan_analysis("统计各应用使用了多久", schema, **kwargs)
# 展示 first 的 question/options；从可信服务端状态读取 pending_plan。
result = plan_analysis("统计各应用使用了多久", schema, confirmed={"input_unit": "minutes", "output_unit": "hours"},
                       pending_plan=first["pending_plan"], **kwargs)
```

`result` 是计划而非查询结果。C 接入前需与 A/B 约定 HTTP 状态和澄清格式；D 需用销售、已有时长和起止时间等数据验证工具组合、单位与最终结果。工具未实现、文件无权限、状态失效或计算失败时，应返回可读错误而非伪造结果。
