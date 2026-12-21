# A 与 B 的通用数据分析工具接口草案

## 当前进度

`datatalk.agent_planner.plan_analysis` 根据问题和 `TableSchema` 让模型提出最多五步有序计划，并校验工具、字段、步骤顺序与参数；需要时返回澄清。规划器只输出计划、不读取 CSV；执行由 `datatalk.agent_executor.execute_plan` 实现最小版本，详见 [执行器接口](agent-executor.md)。**两者均未接入 `/api/questions`，也没有实现时间差、多表比较或预测，旧销售查询流程不受影响。**

仅发送用户问题、表名和字段名/类型，不发送 CSV 行或查询结果；问题和字段名本身也可能敏感。模型结果是建议，即使计划通过校验也不能证明数据含义或最终结果正确。

## 通用工具及数据流

同一套能力可用于销售、时间等表。单个计划必须有且仅有一个 `aggregate`，步骤按筛选 → 可选计算时长 → 聚合 → 可选排序 → 可选限制数量的顺序执行，总步数不超过 5。

| 工具 | 输入参数 | 输出语义 |
| --- | --- | --- |
| `filter` | `field`, `operator`（`eq/ne/gt/gte/lt/lte`）, `value` | 保留列，只保留符合条件的行；筛选值须出现在用户原问题中 |
| `calculate_duration` | `start`, `end` | 新增数值列 `duration_seconds`，起止列不同且不能与已有列冲突；需要时区、跨天、重叠和展示单位确认 |
| `aggregate` | `measure`, `operation`（`sum/avg/count`）, `group_by`, `measure_kind`（`duration/other`） | 最多 3 个分组列和 `value` 列；`count` 建议定义为统计该字段非空行数，需 B 在执行器中确认 |
| `sort` | `field`, `direction`（`asc/desc`） | 按当前可用字段排序 |
| `limit` | `count`（整数 1–100） | 限制返回行数，只能作为最后一步 |

分组后的字段空间只保留分组列和 `value`，后续不能引用已消失的原始列。`duration_seconds` 是内部规范单位；按用户确认单位输出的换算需要 B 执行层实现。`measure_kind` 用于提示是否需要确认时长单位，不能将模型判断当作事实。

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
  "confirmed": {"unit": "minutes"}
}
```

另一种表只有开始和结束时间时，计划先 `calculate_duration`，再聚合 `duration_seconds`，可继续排序。没有对应原始列、错误类型、未知工具、额外参数、超长计划、非法顺序和聚合后的消失字段都被拒绝。目前尚未实现别名归一、日期范围推断和额外确认值的引用。

## A 与 B 的接口分工

**A：计划与澄清。**接收授权数据集的 `TableSchema` 和问题，调用模型选择工具；对名称、参数、列类型、顺序及资源边界做静态校验。已知时间场景先请求单位、时区、跨天和重叠等选择；无法判断时不应猜。输出计划和确认口径，不执行文件读取或 SQL。

**B：授权与执行。**提供已授权数据集及准确 schema；接收绑定用户、文件版本、问题与澄清状态的计划，在执行前独立重新验证白名单、参数、字段与权限；使用受控入口计算，限制时间、内存、结果大小并返回稳定错误。SQL 必须经过现有只读安全校验，不能直接拼接模型文本，也不能把客户端计划当作授权。

调用形式已按最小版本落地为 `datatalk.agent_executor.execute_plan(file_id, plan)`，目前仅支持当前单个 CSV 的 `filter`、`aggregate`、`sort`、`limit`，不含时间差、多表、预测或 HTTP 接口，详见 [执行器接口](agent-executor.md)。成功返回 `status`、`columns`、`rows`、`source`、`sql` 和 `message`；失败时抛出带受控错误码和中文说明的 `DataError`。数值类型、单位、空值、排序、溢出和脱敏规则仍需在后续扩展前共同冻结。

对起止时间，需要约定时区及夏令时、非法时间、跨天拆分、负时长、数据重叠和结果单位。若选择 `union`（合并重叠），如何按应用和日期分组必须有明确数学定义；B 尚未实现时不得声称支持。已有时长列的记录粒度、重复和重叠仍需确认，不能直接称为不重复的总活跃时间。

## 澄清与状态安全

使用已有时长列时，基于字段/问题的有限提示和 `measure_kind` 请求单位，不能保证覆盖所有表达。起止时间按顺序确认 `timezone`、`cross_day`、`overlap` 和 `unit`；时区当前仅 UTC 与 Asia/Shanghai。

澄清时返回的 `pending_plan` 是内部状态，服务端应绑定同一用户、文件版本、原问题与会话并设置过期，**不能相信客户端提交的计划或确认状态**。再次调用 `plan_analysis` 时传入服务端保存的 `pending_plan` 和用户实际选择的 `confirmed`；每次重新检查计划。状态存储、身份绑定和 HTTP 接口尚未实现。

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
result = plan_analysis("统计各应用使用了多久", schema, confirmed={"unit": "minutes"},
                       pending_plan=first["pending_plan"], **kwargs)
```

`result` 是计划而非查询结果。C 接入前需与 A/B 约定 HTTP 状态和澄清格式；D 需用销售、已有时长和起止时间等数据验证工具组合、单位与最终结果。工具未实现、文件无权限、状态失效或计算失败时，应返回可读错误而非伪造结果。
