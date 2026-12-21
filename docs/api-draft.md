# 接口草案

> 联调版。B 已实现上传、取表结构及受控查询；A 已实现最小提问接口和 Agent 最小后端联通。自动修复和图表仍待实现。见 [上传验证](B-upload.md) 和 [查询验证及运行说明](B-query.md)。

## 上传数据（B，已实现）

`POST /api/files` 使用 `multipart/form-data`，只上传一个名为 `file` 的文件。浏览器使用 FormData，交给浏览器生成带 boundary 的 Content-Type。成功为 HTTP 200。以下为样例文件的响应，实际 file_id 每次生成。

```json
{
  "file_id": "44d24974953a403485b29a4cf37cbbec",
  "filename": "sample_sales.csv",
  "row_count": 12,
  "columns": [
    {"name": "订单编号", "type": "string"},
    {"name": "订单日期", "type": "date"},
    {"name": "商品名称", "type": "string"},
    {"name": "商品类别", "type": "string"},
    {"name": "销售地区", "type": "string"},
    {"name": "销售数量", "type": "number"},
    {"name": "订单金额", "type": "number"},
    {"name": "订单状态", "type": "string"}
  ],
  "warnings": []
}
```

- C 保存 `file_id`，按列顺序展示概览。缺列和 GBK 转码信息在 `warnings` 中，均为成功上传。无警告时返回空数组。
- 上传只保留当前文件。新文件上传成功后旧 ID 立即失效，C 清空上一次的结果和澄清状态。上传失败仍可继续使用原文件。服务重启后需要重新上传。
- 非 CSV、表头和格式错误返回 HTTP 400 + `INVALID_ARGUMENT`，列数超限返回 400 + `RESOURCE_EXCEEDED`，文件超限返回 413 + `RESOURCE_EXCEEDED`。C 对非 2xx 也应读取响应 JSON。

```json
{"status":"error","code":"INVALID_ARGUMENT","message":"列名重复，请将重复列重命名后再上传。"}
```

## B 与 A 的 Python 接口

### 已可用

```python
from datatalk.data_service import execute_query, get_schema
from datatalk.errors import DataError

# A 的路由与 B 的上传路由运行在同一个 FastAPI 进程内。
schema = get_schema(file_id)  # datatalk.sql_generator.TableSchema
```

`get_schema(file_id: str) -> TableSchema` 从实际文件生成字段，表名为 `sales`。内部类型为 VARCHAR、INTEGER、DECIMAL、DATE。A 把 schema 传给现有 process_question，不能把文件内容、示例行或查询结果附在模型请求里。失效 ID 抛出 DataError，code 为 INVALID_ARGUMENT，http_status 为 404。异常可用 `exc.as_dict()` 获取 status、code 和 message。B 的 app 已注册 DataError 处理器。

建议 A 在单独的模块中定义 APIRouter，由 B 在 `datatalk/app.py` 中通过 include_router 接入。不要启动另一个进程读取同一个 file_id。

### 查询执行（已可用）

`datatalk.data_service.execute_query(file_id: str, sql: str) -> dict`。仅限后端调用。成功返回以下结构，source 为文件名，提问接口补充筛选条件。示例来自 DuckDB 实测。

```json
{"status":"success","columns":["销售总额"],"rows":[[1432]],"sql":"SELECT SUM(\"订单金额\") AS \"销售总额\" FROM \"sales\" WHERE \"订单状态\" = '已完成'","source":"sample_sales.csv","message":""}
```

- 列名数组与二维行数组按位置对应，兼容 D 的判定器。日期和时间戳使用 ISO 字符串，空值用 null。高精度数值可能以字符串返回，见查询验证记录。空结果返回 success、空 rows 和提示。
- 失败抛出 DataError。建议只对 EXECUTION_ERROR 尝试一次修复，新 SQL 仍从同一入口校验。策略拒绝、资源超限或失效 ID 不重试。仅传递固定错误分类和脱敏提示，不转发驱动的原始异常。单库内存预算 128 MB，执行及读取预算 10 秒，最多 1000 行、约 2 MiB 结果。超限不返回部分行。

## 提问（A，最小实现）

`POST /api/questions`，首次提交 `{"file_id":"...","question":"已完成订单的销售总额是多少？"}`。需要澄清时返回 `clarification_id`、问题 `question` 和选项字典 `options`，再次提交 `{"file_id":"...","clarification_id":"...","choice":"amount"}`；`choice` 为选项键。如果还有后续澄清，会返回新的标识。标识绑定文件、原问题和累计选项，一次使用有效，15 分钟后过期。状态仅保存在当前进程；文件替换或服务重启后需要重新提问。无效选择不会消耗标识；选择有效后即消耗，生成或执行失败时需重新提问。

响应统一使用 `status` 区分：

- `clarification_required`：包含待确认问题、可选项及澄清标识。
- `success`：包含结果列、行、SQL、数据来源、筛选条件与可选图表类型。
- `error`：包含稳定错误代码及可读提示；不能将错误展示为查询成功。

成功返回 B 的查询结果并附带 `clarifications` 和生成次数 `generation_attempts`。对确认过的销量指标和订单范围，使用保守规则检查 SQL 是否有明显不一致；未通过时使用固定反馈重新生成一次，仍无法确认则以 HTTP 200 返回 `NOT_ANALYZABLE`，不执行查询。该检查并不能证明结果正确，复杂但有效的查询也可能被拒绝。B 的安全检查仍是必经入口。无效状态、策略拒绝和服务不可用等错误使用非 2xx HTTP 状态及错误 JSON；评测客户端读取非 2xx 的响应体并记录其中的 `code`。模型请求和 DuckDB 分别有各自超时，暂未设置整条链路总超时。SQL 执行失败后的修复及图表尚未实现。

明确写操作请求、预测/因果推断及部分可由表结构判断的缺失字段、字段类型问题，在澄清前处理；这只是有限规则，不代表所有问题都能提前分类。模型可以返回空 SQL、拒答 `code` 和说明；只接受下表中业务拒答码及 `POLICY_DENIED`，未知拒答码统一按 `NOT_ANALYZABLE` 处理。业务拒答返回 HTTP 200，`POLICY_DENIED` 返回 403；模型超时返回 408 `TIMEOUT`，连接、配置或上游服务故障返回 503 `DEPENDENCY_UNAVAILABLE`。错误响应没有查询结果行，模型未拒答时生成的 SQL 仍须经过 B 的安全校验。

## Agent 提问（最小后端联通，已实现）

`POST /api/agent/questions` 将计划器、服务端澄清状态和工具执行器串联起来，返回实际查询结果。旧的 `POST /api/questions` 保持不变。当前只支持单表 `filter`、`calculate_duration`、`aggregate`、`sort`、`limit`，未实现前端、SQLite、多表比较和预测。

### 首次提问

```json
{"file_id":"...","question":"各应用的使用时长是多少？","session_id":"可选"}
```

- `file_id` 必须对应当前上传文件；不存在或已被新上传替换时返回 404。
- `session_id` 可选；不传时服务端生成并返回，后续澄清必须带回同一个值。
- 请求模型不允许额外字段：客户端提交 `plan`、`pending_plan`、`confirmed` 等会被 422 拒绝；服务端只使用自己保存的计划和确认状态。

需要澄清时返回：

```json
{
  "status": "clarification_required",
  "session_id": "...",
  "clarification_id": "...",
  "id": "timezone",
  "question": "开始和结束时间采用哪个时区？",
  "options": {"UTC": "UTC", "Asia/Shanghai": "中国标准时间（上海）"}
}
```

- `clarification_id` 为一次性令牌；`id` 为当前澄清项（`input_unit`、`output_unit`、`unit`、`timezone`、`cross_day`、`overlap`）。已有时长列求和/均值分别确认原始单位和输出单位；起止时间计算的 `unit` 为输出单位。
- 服务端在单进程内存中保存已验证的 `pending_plan`、累计选择、原问题、文件、会话和当前澄清项；15 分钟过期；响应不返回 `pending_plan`。
- 同一计划可能连续返回多个澄清；每次有效选择都会生成新的 `clarification_id` 并消耗旧令牌。
- 无效选项、错误文件/会话/原问题不会消耗令牌；有效选择会消耗令牌，后续规划或执行失败时需重新提问；令牌过期、文件被替换或服务重启后同样需要重新提问。

### 继续澄清

```json
{
  "file_id": "...",
  "session_id": "...",
  "clarification_id": "...",
  "choice": "Asia/Shanghai"
}
```

- `session_id`、`clarification_id`、`choice` 必填；可额外提供 `question`，但必须与服务端保存的原问题一致。
- 服务端从内存状态读取 `pending_plan` 和累计 `answers`，重新调用计划器校验，不读取客户端计划或确认。
- 仍有后续澄清时返回新的 `clarification_required`；全部确认完成后调用执行器。

### 最终成功

```json
{
  "status": "success",
  "session_id": "...",
  "columns": ["应用", "value"],
  "rows": [["浏览器", 210.0]],
  "source": "sample_time.csv",
  "sql": "WITH ... SELECT ...",
  "message": "...",
  "clarifications": {"timezone": "Asia/Shanghai", "cross_day": "split", "overlap": "separate", "unit": "minutes"},
  "plan": {
    "status": "ready",
    "steps": [
      {"tool": "calculate_duration", "arguments": {"start": "开始时间", "end": "结束时间"}},
      {"tool": "aggregate", "arguments": {"measure": "duration_seconds", "operation": "sum", "group_by": ["应用"], "measure_kind": "duration"}}
    ],
    "confirmed": {"timezone": "Asia/Shanghai", "cross_day": "split", "overlap": "separate", "unit": "minutes"}
  }
}
```

- `columns`/`rows`/`source`/`sql`/`message` 来自执行器；执行前再次校验文件、计划和参数，并复用只读 DuckDB 安全与资源限制。
- 已有时长列求和或均值成功时，`unit` 为结果输出单位（`seconds` / `minutes` / `hours`）；`clarifications` 包含 `input_unit` 和 `output_unit`。`count` 是记录数，不做时长单位换算。
- `clarifications` 为服务端累计确认结果；`plan` 为最终验证后的计划。客户端不能提供或覆盖这些值。
- 时间差及异常时间文本的处理见 [执行器接口](agent-executor.md)。

### 状态、错误与范围

- 澄清状态仅在当前单进程内存中保存；服务重启后失效。当前没有 SQLite 历史记录、持久化会话或跨设备恢复。
- 计划校验失败（非法工具、字段、顺序等）返回 HTTP 200 和 `{"status":"error","code":"NOT_ANALYZABLE","message":"..."}`；模型拒答按业务错误返回（`POLICY_DENIED` 为 403）；模型超时为 408 `TIMEOUT`；模型不可用为 503 `DEPENDENCY_UNAVAILABLE`。
- 文件失效返回 404；澄清失效、会话/问题不匹配或选项非法返回 400 `INVALID_ARGUMENT`；执行阶段的安全拒绝、资源超时和查询错误沿用执行器与现有 `DataError` 错误码，不返回部分结果行。
- 暂不实现前端、SQLite、多表比较、预测和 HTTP 之外的 Agent 能力；未替换旧 `/api/questions`。

## 模块当前 Python 接口

`process_question` 是供 HTTP 路由调用的本地函数。首次调用传原问题和表结构；如果返回 `clarification_required`，调用方保存原问题、表结构与返回的 `id`，呈现 `question` 和 `options`，将所选选项键加入 `answers` 字典后再次调用。可能连续返回多次澄清。全部完成后返回 `sql_generated`、`sql`、`message`、已确认的 `clarifications` 和 `generation_attempts`；这只表示 SQL 已生成，不表示查询成功。生成或校验异常分别以 `GenerationError`、`DataError` 抛出。当前 HTTP 路由使用单进程短期状态绑定澄清与文件、原问题，尚未实现持久化或多用户会话隔离。

### 内部状态与 HTTP 状态的对应

`sql_generated` 只存在于 `process_question` 的返回值中，表示 SQL 已生成、尚未校验和执行，不是 HTTP 响应状态。保留这个状态，是为了让调用方能区分“需要澄清”“SQL 已生成”“查询成功”三种情况，避免把未经校验的 SQL 当作结果。

HTTP 层不直接返回 `sql_generated`。`/api/questions` 收到该状态后，由后端完成校验与执行再决定响应：

| 模块返回 | 后端动作 | HTTP 响应 |
| --- | --- | --- |
| `clarification_required` | 保存原问题与已确认口径 | 同状态，附问题、选项与澄清标识 |
| `sql_generated` | 校验候选 SQL 并执行 | 成功时 `success`，附结果列、行、SQL、来源与筛选条件；失败时 `error`，附错误码 |
| 抛出 `ModelRefusal` | 校验模型返回的拒答码 | 业务拒答返回 HTTP 200；`POLICY_DENIED` 返回 403 |
| 抛出 `ModelTimeout` / `GenerationError` | 区分超时与其他模型故障 | 分别返回 408 `TIMEOUT` / 503 `DEPENDENCY_UNAVAILABLE` |

评测脚本只按 HTTP 响应判定。`sql_generated` 不带结果行，若原样返回，数值题与键值对题都会被判为未完成。

## 错误码

> 本表由 D 依据 `eval/` 的判定需求提出，属于草案，待 A、B 确认后生效。改动需同步 `eval/run_eval.py` 的 `REFUSE_CODES` 与 `eval/README.md`。

前端与评测脚本都按 `code` 分支，不解析中文措辞。措辞可以调整，`code` 定下后不再随意改动。

| code | 含义 | 触发示例 | 是否算拒答 | 可重试 | 前端动作 |
| --- | --- | --- | --- | --- | --- |
| `OUT_OF_SCOPE` | 问题超出能力范围 | "预测明年销售额" | 是 | 否 | 说明边界，给 2 至 3 个可问的问题示例 |
| `NO_SUCH_FIELD` | 数据中不存在所需字段 | 问"利润率"但无成本列 | 是 | 否 | 指出缺少哪一列，建议换问法 |
| `UNSUPPORTED_FIELD` | 字段存在但不支持该计算 | 对文本列求均值 | 是 | 否 | 说明该字段支持哪些聚合 |
| `NOT_ANALYZABLE` | 问题无法解析为查询 | 与数据无关的闲聊 | 是 | 否 | 请求澄清或换问法 |
| `INVALID_ARGUMENT` | 请求参数缺失或类型错 | 缺 `file_id` | 否 | 否 | 修正请求（前端 bug） |
| `POLICY_DENIED` | 被只读策略拒绝 | 生成 `DROP TABLE` | 否 | 否 | 提示不支持写操作 |
| `TIMEOUT` | 查询或模型超时 | 超过 10 s | 否 | 是（一次） | 提示重试 |
| `EXECUTION_ERROR` | SQL 执行失败 | 类型不匹配 | 否 | 最多修复一次 | 提示已尝试修复及原因 |
| `RESOURCE_EXCEEDED` | 超出内存/行数/字节限制 | 结果超过 100 万行 | 否 | 否 | 提示收窄时间或维度 |
| `DEPENDENCY_UNAVAILABLE` | 模型或远程依赖不可达 | LLM 返回 429/5xx | 否 | 有限 | 提示稍后重试，不猜结果 |

约定：

1. 响应同时给出 `code` 与 `message`。`message` 面向用户，可随时修改；`code` 一经确定不再改动。
2. 拒答类错误（前四个）不得返回 `rows`。返回了数据就不算拒答。
3. 空结果是正常业务结果，不用 `error`：返回 `status=success`、0 行与说明文案，例如"该时间段内无数据"。
4. 新增 `code` 需走 PR，并同步更新 `eval/` 的判定表与本文档。
