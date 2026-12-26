# 接口草案

> 联调版。B 已实现上传（CSV / Excel .xlsx）、取表结构、受控查询、单用户历史会话（SQLite 索引 + 持久化数据文件，多文件与 100 MB/20 个数据表配额）和多表比较；A 已实现最小提问接口、Agent 计划/执行/时长计算；C 已实现电脑网页、差异化图表、历史视图和多表比较；D 已实现分析报告页面与接口。独立月度预测页面、公开预测接口和 Agent 预测流程已移除，预测与回测计算核心保留为内部模块。自动修复仍由 A 跟进；手机网页适配、Excel 工作表下拉选择、图表点击下钻与深度分析面板已由 C 完成。见 [上传验证](B-upload.md)、[查询验证及运行说明](B-query.md)、[历史会话](history-sessions.md) 和 [前端实现](C-frontend.md)。

> 2026-12-22 需求扩展：同一会话支持多份 CSV / Excel 数据表（单次上传硬上限 100 MB，会话原文件总量不超过 100 MB，最多 20 个数据表），多表分别汇总后比较，不做自动 JOIN。多文件会话、配额、多表比较和 `.xlsx` 导入已实现；Excel 默认读取第一张可见工作表，上传接口可用 `sheet` 参数选择，详见文末“多文件会话、配额与 Excel 导入”。

## 上传数据（B，已实现）

`POST /api/files` 使用 `multipart/form-data`，只上传一个名为 `file` 的文件。浏览器使用 FormData，交给浏览器生成带 boundary 的 Content-Type。支持 `.csv` 与 `.xlsx`；Excel 可通过查询参数 `sheet` 指定可见工作表，未指定时读取第一张可见工作表。成功为 HTTP 200。以下为样例文件的响应，实际 file_id 每次生成。

前端在选中 `.xlsx` 后会先读取工作表列表：`POST /api/files/sheets` 同样使用 `multipart/form-data` 只上传一个名为 `file` 的 `.xlsx`，返回 `{"format":"xlsx","sheets":["可见工作表名…"],"default_sheet":"第一张可见工作表名"}`。该接口只列可见工作表，不解析数据行、不创建 `file_id`、不写入历史、不替换当前内存文件；损坏、加密或非 `.xlsx` 返回 400 `INVALID_ARGUMENT`，超限返回 413 `RESOURCE_EXCEEDED`。隐藏工作表不会出现在列表中。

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
  "warnings": [],
  "format": "csv",
  "sheet": null,
  "sheets": []
}
```

- C 保存 `file_id`，按列顺序展示概览。GBK 转码等文件解析信息在 `warnings` 中；不再按销售表模板提示缺列。无警告时返回空数组。
- 上传只保留当前内存查询文件。新文件上传成功后旧 ID 立即失效，C 清空上一次的结果和澄清状态。上传失败仍可继续使用原文件。当前 `/api/questions` 与 `/api/agent/questions` 使用内存状态，服务重启后仍需重新上传；原始数据文件和元数据会同时写入历史存储，供 `/api/sessions` 重启恢复和继续分析使用。
- 不支持的文件格式、表头和格式错误返回 HTTP 400 + `INVALID_ARGUMENT`，列数超限与文件超限按对应 `RESOURCE_EXCEEDED` 返回（超大上传为 413）。C 对非 2xx 也应读取响应 JSON。

```json
{"status":"error","code":"INVALID_ARGUMENT","message":"列名重复，请将重复列重命名后再上传。"}
```

## 上传后概览与推荐问题

- 上传响应和历史会话的 `file`、`files[]` 新增 `suggested_questions: string[]`。只使用字段名和类型生成问题，切换文件后读取对应文件的列表。原始 `columns` 结构不变。
- 尚未创建会话时，调用 `POST /api/files/overview`，请求体为 `{"file_id":"<当前文件 ID>"}`。仅接受当前内存文件，旧 ID 返回 404。成功响应与会话概览一致，`session_id` 为 null。已有会话时使用下节接口。
- 两种概览均新增 `summary`、`suggested_questions` 和 `fields[]` 内的 `label_zh`、`role`、`description`。聊天概览复用相同字段，在原表格末尾追加中文参考名与字段说明。详见[概览字段与限制](B-analysis.md#1-数据概览-overview)。

## 会话内数据分析（B，已实现）

四个接口均使用 `POST /api/sessions/{session_id}/analysis/` 加下表路径，JSON 请求体必须带本会话的 `file_id`。使用原表字段和结构化参数。成功结果包含 `scope`、`source`、`sheet`、`warnings` 和实际执行的 `sql_statements`。见[参数、响应、点击下钻及验算示例](B-analysis.md)。

| 路径后缀 | 用途 | 主要结果 |
| --- | --- | --- |
| `overview` | 全表数据概览 | 行数、重复数、字段缺失率、基本统计及直方图 |
| `drilldown` | 保留筛选条件，按指定字段分组 | `columns`、`rows`、`sql`、匹配行数与缺失数 |
| `comparison` | 自然月环比或同比 | `baseline`、`current`、`change`、`change_rate` |
| `contribution` | 对合计或计数的差额做分组拆分 | 对比结果及按绝对变化量降序的 `columns`、`rows` |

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

当前实现的澄清标识包括 `metric`（销量指数量还是金额）、`order_status`（订单范围）、`ranking_granularity`（按商品还是商品类别）、`ranking_metric`（排名指标）、`average_order_value`（客单价分母）和 `contribution_metric`（贡献占比指标）。明确写出“仅已完成”“含取消”等状态范围时不再触发订单范围澄清。澄清问题、选项和顺序由服务端返回，客户端只回传选项键。

响应统一使用 `status` 区分：

- `clarification_required`：包含待确认问题、可选项及澄清标识。
- `success`：包含结果列、行、SQL、数据来源、筛选条件与可选图表类型。
- `error`：包含稳定错误代码及可读提示；不能将错误展示为查询成功。

成功返回 B 的查询结果并附带 `clarifications` 和生成次数 `generation_attempts`。对确认过的销量指标和订单范围，使用保守规则检查 SQL 是否有明显不一致；未通过时使用固定反馈重新生成一次，仍无法确认则以 HTTP 200 返回 `NOT_ANALYZABLE`，不执行查询。该检查并不能证明结果正确，复杂但有效的查询也可能被拒绝。B 的安全检查仍是必经入口。无效状态、策略拒绝和服务不可用等错误使用非 2xx HTTP 状态及错误 JSON；评测客户端读取非 2xx 的响应体并记录其中的 `code`。模型请求和 DuckDB 分别有各自超时，暂未设置整条链路总超时。SQL 执行失败后的自动修复尚未实现；图表已实现。

服务端对 `销售地区`、`商品类别` 的字面量做有限别名归一：只有当 SQL 中的值（如“华东地区”“食品类别”）不在当前数据中，而去掉“地区”或“类别”后缀后的值存在时才替换；数据同时存在两个值时保留原值。该规则不改变字段、指标或筛选范围。

明确写操作请求、预测/因果推断及部分可由表结构判断的缺失字段、字段类型问题，在澄清前处理；这只是有限规则，不代表所有问题都能提前分类。模型可以返回空 SQL、拒答 `code` 和说明；只接受下表中业务拒答码及 `POLICY_DENIED`，未知拒答码统一按 `NOT_ANALYZABLE` 处理。业务拒答返回 HTTP 200，`POLICY_DENIED` 返回 403；模型超时返回 408 `TIMEOUT`，连接、配置或上游服务故障返回 503 `DEPENDENCY_UNAVAILABLE`。错误响应没有查询结果行，模型未拒答时生成的 SQL 仍须经过 B 的安全校验。

## Agent 提问（最小后端联通，已实现）

`POST /api/agent/questions` 和 `POST /api/sessions/{session_id}/questions` 均支持单表工具分析。计划可包含筛选，选择 `select`、`aggregate`、`sum_product` 或 `multi_aggregate` 中的一种输出。明细和普通聚合还可排序和限制行数。详见[规划器](agent-planner.md)。临时接口在单进程内保存澄清状态，历史会话由 SQLite 保存。经典 `POST /api/questions` 保持原有行为。预测与回测只保留内部计算核心。

### 乘积合计与多指标汇总

单表 Agent 成功结果可用 `POST /api/sessions/{session_id}/messages/{source_id}/rerun` 调整。原消息 ID 标识不可变的计划版本。请求体只接受 `file_id` 和修改后的 `steps` 数组，沿用[计划结构](agent-planner.md)。可更换字段、计算参数、筛选、分组、排序和数量，保留原有核心工具类型。服务端复核会话、原文件和计划，不接收 SQL、已确认参数或客户端指定的结果。重新计算不调用模型，涉及公式、单位或时间等口径时重新确认，续答沿用当前会话 questions 接口，发送 clarification_id 与 choice。新消息的 context.referenced_message_id 指向原消息，原结果不变。

用户提问后，服务端返回 `clarification_required`，`id` 为工具名。确认卡展示本次的公式或指标列表、筛选范围和空值规则。用最新 `clarification_id` 和 `choice` 继续，临时接口还需原 `file_id` 和 `session_id`。选择 `confirm` 执行，选择 `cancel` 结束并返回 `OUT_OF_SCOPE`。客户端不提交工具计划。

| 用户问题 | 服务端计划的最后一步 | 结果 |
| --- | --- | --- |
| 所有订单的总销售额是多少？ | `{"tool":"sum_product","arguments":{"left":"Quantity","right":"UnitPrice","group_by":[]}}` | 返回 `Quantity × UnitPrice 合计`。保留负数，不额外排除取消或退货记录。按国家分组时可用 `["Country"]` 作为 `group_by` |
| 一共有多少个不同国家、客户和商品？ | `{"tool":"multi_aggregate","arguments":{"metrics":[{"measure":"Country","operation":"distinct_count"},{"measure":"CustomerID","operation":"distinct_count"},{"measure":"StockCode","operation":"distinct_count"}]}}` | 一行三列，分别按国家、客户编号、商品编码去重。空客户编号不计。如果需要按名称去重，请取消后指定 `Description` |

两个工具只接受前置 `filter`，总步数上限仍为 5。返回的 `columns` 使用各自的指标名称，`rows`、`sql`、`plan` 与 `clarifications` 沿用现有结构。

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

- `clarification_id` 为一次性令牌；`id` 为当前澄清项（`input_unit`、`output_unit`、`unit`、`timezone`、`cross_day`、`overlap`）。已有时长列求和/均值/最大值/最小值分别确认原始单位和输出单位；`count/distinct_count` 不询问单位。起止时间计算的 `unit` 为输出单位。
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
- 已有时长列求和/均值/最大值/最小值成功时，`unit` 为结果输出单位（`seconds` / `minutes` / `hours`）；`clarifications` 包含 `input_unit` 和 `output_unit`。`count` 统计非空记录数，`distinct_count` 统计非空且去重后的值数，均不做时长单位换算。
- `clarifications` 为服务端累计确认结果；`plan` 为最终验证后的计划。客户端不能提供或覆盖这些值。
- 明细查询的 `columns`/`rows` 是 `select` 所选字段；普通 `aggregate` 查询输出分组列和 `value`。带 `limit` 的结果在 `message` 中说明空值置后、并列排序字段以及仅返回前 N 行；按天 Top N 的明细若日期不唯一或存在空日期，会返回 `NOT_ANALYZABLE` 的具体限制提示，不会把记录数当作天数。
- 问题询问“人数/多少种/去重”时，若计划没有使用 `distinct_count`，规划器返回 `NOT_ANALYZABLE` 的具体说明；字段是否确实是唯一标识仍由模型根据真实列名选择，后端不能自动证明字段语义。
- 时间差及异常时间文本的处理见 [执行器接口](agent-executor.md)。

### 状态、错误与范围

- 本接口的澄清状态仅在当前单进程内存中保存；服务重启后失效。需要跨重启恢复时使用下一节的历史会话接口；该接口把会话、问题、澄清状态和结果保存到 SQLite，并把原始数据文件保存到服务端持久目录。仍未实现跨设备恢复。
- 计划校验失败（非法工具、字段、顺序等）返回 HTTP 200 和 `{"status":"error","code":"NOT_ANALYZABLE","message":"..."}`；模型拒答按业务错误返回（`POLICY_DENIED` 为 403）；模型超时为 408 `TIMEOUT`；模型不可用为 503 `DEPENDENCY_UNAVAILABLE`。
- 文件失效返回 404；澄清失效、会话/问题不匹配或选项非法返回 400 `INVALID_ARGUMENT`；执行阶段的安全拒绝、资源超时和查询错误沿用执行器与现有 `DataError` 错误码，不返回部分结果行。
- 电脑网页使用历史会话接口进行 Agent 分析；历史会话支持最多 20 个数据表（CSV / Excel）的后端管理，网页可添加多份文件并进行有限比较。当前没有面向用户的预测入口；旧 `/api/questions` 保留。

## 历史会话（SQLite + 数据文件，单用户最小后端，已实现）

本分支按单用户、每个会话最多 20 个数据表（CSV / Excel）实现历史会话的后端版本，不包含账号系统和跨用户隔离，仍按单个 uvicorn worker 运行。电脑网页已接入历史会话，页面可添加多份数据表并进行有限比较。旧的 `/api/questions`、`/api/agent/questions` 和 `/api/files` 保持兼容；历史会话使用 `/api/sessions` 接口。实现和测试说明见 [历史会话](history-sessions.md)。

### 存储与恢复

- 默认数据目录为项目根目录下的 `uploads/`，可用环境变量 `DATATALK_DATA_DIR` 覆盖。目录及 SQLite 文件已加入 `.gitignore`，不要提交真实用户数据文件、上传文件或数据库。
- 原始 CSV / Excel 保存为 `uploads/files/<file_id>.csv` 或 `<file_id>.xlsx`，SQLite 数据库为 `uploads/history.sqlite3`，原始文件内容不存入 SQLite。
- SQLite 保存 `files`（文件名、SHA-256、大小、行数、列和警告，以及文件格式、已选工作表和可用工作表列表）、`sessions`（会话标题、主文件 `file_id`、当前有效上下文消息 `current_context_message_id`、创建/更新时间）、`session_files`（会话与最多 20 个数据表的关联、position 和主/副角色）和 `messages`（问题、状态、待确认状态、累计确认、计划、文件标识、上下文快照、该轮使用的上下文、最终结果、错误）。`sessions.file_id` 继续作为第一份/主文件兼容字段；旧数据库启动时会自动补写 `session_files` 主文件关联和上下文相关列。`messages` 中保存澄清令牌、待校验计划、选项和过期时间，因此服务重启后仍可继续未完成的澄清。
- `/api/files` 上传成功时仍返回原响应；同时把原始数据文件和文件元数据写入历史存储。上传失败或持久化失败不会替换当前内存文件。
- 服务重启后，会话列表、详情和历史结果从 SQLite 读取，多份数据表的关联和文件状态都会恢复；继续提问时根据所选数据表的 `file_id` 从磁盘重新载入原始数据文件。若任一文件缺失、大小变化或 SHA-256 不一致，不会用同名文件顶替，并在 `files`/`files_message` 中明确提示。

### 接口

#### 1. 创建会话

`POST /api/sessions`

```json
{"file_id":"...","title":"可选标题"}
```

`file_id` 来自 `/api/files`，作为会话第一份/主文件。成功返回会话详情（初始 `messages` 为空），包含 `session_id`、标题、兼容字段 `file`、文件列表 `files`（此时长度 1）、`files_available`、`files_message` 和 `messages`。未提供标题时使用文件名。文件不存在或已缺失时返回 404 `INVALID_ARGUMENT`。

#### 2. 列出会话

`GET /api/sessions`

```json
{
  "sessions": [
    {
      "session_id": "...",
      "title": "sample_sales.csv",
      "file": {
        "file_id": "...",
        "filename": "sample_sales.csv",
        "row_count": 12,
        "columns": [{"name": "订单编号", "type": "string"}],
        "warnings": [],
        "size_bytes": 1234,
        "created_at": "...",
        "available": true,
        "message": "",
        "position": 0,
        "role": "primary"
      },
      "files": [
        {
          "file_id": "...",
          "filename": "sample_sales.csv",
          "row_count": 12,
          "columns": [{"name": "订单编号", "type": "string"}],
          "warnings": [],
          "size_bytes": 1234,
          "created_at": "...",
          "available": true,
          "message": "",
          "position": 0,
          "role": "primary"
        }
      ],
      "files_available": true,
      "files_message": "",
      "created_at": "...",
      "updated_at": "...",
      "message_count": 1,
      "last_question": "已完成订单的订单金额合计是多少？"
    }
  ]
}
```

按 `updated_at` 倒序。`files` 按 `position` 排序，长度 1 或 2；`file` 始终是 `position=0` 的主文件，保留旧前端兼容。`files_available` 仅在会话至少一份文件且所有文件可用时为 `true`；`files_message` 汇总所有缺失/变化文件的明确提示。列表检查文件存在性和大小；打开会话和继续提问时另外校验 SHA-256。

#### 3. 打开会话

`GET /api/sessions/{session_id}`

返回会话、`files`（1 至 20 份）、兼容字段 `file`（主文件）、当前有效上下文 `context`（可为 `null`）和消息列表。每个消息包含 `message_id`、原问题、`status`（`pending` / `clarification_required` / `success` / `error`）、`file_id`、`clarification`、累计已确认项 `confirmed`、`result` 或 `error`，以及 `context`（该消息成功后产生的上下文快照）和 `context_used`（该轮使用的父上下文/引用关系，可含服务端解析的 `result_reference`）。重新打开会话可回看问题、确认口径、结果列/行、SQL 和来源。

- 任一文件缺失或损坏时仍返回 HTTP 200；该文件的 `available=false`、`message` 给出提示，顶层 `files_available=false`、`files_message` 汇总提示；历史结果不受影响。
- 会话不存在返回 404 `INVALID_ARGUMENT`。
- 待确认消息的 `clarification` 包含 `clarification_id`、`id`、`question`、`options` 和 `expires_at`，可用于恢复或继续该澄清。

#### 4. 关联更多数据表

`POST /api/sessions/{session_id}/files`

```json
{"file_id":"..."}
```

`file_id` 来自另一次 `/api/files` 上传。请求体不允许额外字段。服务端校验会话存在、数据文件存在且 SHA-256 一致、当前会话文件数小于 20；通过后按下一个 `position`（`role=secondary`）关联数据表，并返回更新后的会话详情（含 `files`）。重复关联同一文件返回 409 `INVALID_ARGUMENT`；达到 20 个数据表再关联返回 409；文件不存在或已缺失返回 404；文件内容变化或损坏返回 409。第一份/主文件由创建会话时确定，不能通过此接口替换。

#### 5. 移除数据表

`DELETE /api/sessions/{session_id}/files/{file_id}`

只允许移除主文件以外的数据表（任意 `position>0`）。删除关联并更新会话的 `updated_at`；仅当没有其他会话引用该文件时删除文件元数据及原始数据文件。返回更新后的会话详情，并附带 `removed_file_id` 和 `file_deleted`。尝试移除第一份主文件返回 409；文件未关联到当前会话返回 404。非主文件缺失时仍可移除，继续分析其他数据表。

#### 6. 在会话中提问

`POST /api/sessions/{session_id}/questions`

首次：

```json
{"question":"各应用的使用时长是多少？"}
```

继续澄清：

```json
{"clarification_id":"...","choice":"Asia/Shanghai"}
```

- 请求体不允许额外字段，客户端不能提交 `plan`、`pending_plan`、`confirmed` 等；计划、累计选择和选项均由服务端从 SQLite 读取。
- 普通连续追问沿用原请求格式：`{"question":"再按销售地区统计"}`，服务端读取当前 `context`。成功响应通常包含原有 `status/columns/rows/sql/source/message/plan/clarifications`，并新增 `context`（当前分析快照）。成功单表响应的 `context` 包含 `filters`、`filter_sources`、`metric`、`group_by`、`limit`、`confirmed`、`relation`、`parent_message_id`、`referenced_message_id` 等。
- 服务端对筛选值做来源校验：只接受当前问题、可信上下文中的同一字段筛选、或服务端解析的 `result_reference`；模型不能自行新增筛选值。已确认的时长单位等只在数据源和口径相关时继承。
- 自然语言明确指定文件名或“第 N 张表”时优先于请求中的 `file_id`。纯切换恢复目标表最近一次成功分析。切表同时追问（如“换回第一张表，再按销售地区统计”）会在该表的分析上应用新要求。未指定表时按当前上下文及界面选择处理。同名文件需用表序号消歧，序号越界返回 HTTP 400 `INVALID_ARGUMENT`。完整规则见 [A 模块上下文](A-conversation-context.md)。
- 会话支持数据概览、环比同比、变化贡献和下钻。依次提交 `{"question":"按月统计已完成订单销售额"}`、`{"question":"2月环比"}`、`{"question":"哪些商品类别贡献最大？"}` 和 `{"question":"只看食品，按地区下钻"}` 即可连续分析。缺少月份、比较方式或维度时，按原有 `clarification_id` 和 `choice` 续答。
- 成功响应包含 `analysis_action`（`overview/comparison/contribution/drilldown`）、`scope`、`sql_statements`、`warnings` 及 [B 的相应结果字段](B-analysis.md)，同时提供聊天所需的 `source/columns/rows/sql/summary/message/filters`。概览每列一行，对比含基期、本期、变化量和变化率。比例以小数返回，无法计算时为 null。历史快照使用 `context.analysis_action` 和 `context.analysis_scope`，`context.plan` 为 null。客户端无需提交分析计划。直接调用结构化分析接口仍不写入聊天历史。
- 分析参数不明确时请求澄清或返回 `NOT_ANALYZABLE`。不同历史查询结果的逐项比较仍返回 `OUT_OF_SCOPE`。
- 比较的澄清选项及文件标识保存在服务端；确认后校验关联与文件内容，再执行各表独立受控只读查询。自动 JOIN 或合并仍不支持。
- 仅比较主文件内部不同类别、状态或时间范围（如“比较已完成和已取消订单的订单金额”）的普通单表问题仍正常执行；边界判断不会因为问题里出现“比较”二字就一律拒绝。
- 普通会话问答校验全部关联文件，四项单表深度分析校验目标表。所需文件缺失时返回 404 `INVALID_ARGUMENT`，消息中明确提示具体是第几份数据表及文件名；若文件内容变化或损坏：返回 409 `INVALID_ARGUMENT`。可先移除缺失/损坏的非主文件，再继续分析其余数据表；第一份主文件缺失时需删除会话后重建。失败的提问会作为 `error` 状态保留在历史中，`GET` 详情仍能查看之前的结果，且不会覆盖最后一次成功上下文。
- 当前不实现把缺失文件重新关联到新上传文件；第一份文件需创建新会话，非主文件需先移除原关联再上传并关联。单用户无鉴权，不做跨用户隔离。

连续追问示例：

```json
{
  "question": "再按销售地区统计",
  "file_id": "可选；服务端会结合当前上下文和自然语言明确指定的表"
}
```

成功响应中新增上下文的缩略形式：

```json
{
  "status": "success",
  "columns": ["销售地区", "value"],
  "rows": [["华南", 644], ["华北", 418], ["华东", 370]],
  "source": "sample_sales.csv",
  "sql": "SELECT ...",
  "message": "",
  "clarifications": {},
  "context": {
    "version": 1,
    "message_id": "...",
    "file_id": "...",
    "filename": "sample_sales.csv",
    "filters": [{"field": "订单状态", "operator": "eq", "value": "已完成"}],
    "filter_sources": [{"field": "订单状态", "operator": "eq", "value": "已完成", "source": "inherited"}],
    "metric": {"field": "订单金额", "operation": "sum", "measure_kind": "other"},
    "group_by": ["销售地区"],
    "confirmed": {},
    "relation": "followup",
    "parent_message_id": "..."
  }
}
```

结果值引用示例：“刚才最高的那个类别是什么”只返回保存结果中解析出的单值；用于筛选时，模型只收到 `result_reference` 中的字段/值，不收到完整结果行。

#### 7. 删除会话

`DELETE /api/sessions/{session_id}`

删除会话、消息和所有文件关联；仅当没有其他会话引用对应 CSV 时删除原始文件及其元数据。返回 `{"status":"success","session_id":"...","file_id":"主文件","file_deleted":true,"file_ids":["..."],"files_deleted":["..."]}`；`file_id`/`file_deleted` 保留原有主文件语义，`file_ids`/`files_deleted` 给出全部文件。

### 与旧接口的关系

- `/api/files`、`/api/questions`、`/api/agent/questions` 的请求和响应保持原样；旧的 Agent 提问仍使用单进程内存澄清状态，不自动写入历史会话。
- 历史会话使用同一套计划器、澄清校验和工具执行器；最终结果仍经过相同只读策略与资源限制。
- 历史会话响应保留旧前端使用的 `file`（主文件）和原字段，新增 `files`、`files_available`、`files_message`、`position`/`role` 等字段；现有单文件模板和已接入的网页历史功能无需改动即可继续使用。
- 网页支持关联第二份文件及有限比较；暂不支持网页移除第二份文件、字段映射和分组比较。
- 两表分别汇总，不自动 JOIN；用户须确认字段含义、单位和记录范围一致。
- 历史会话结果按 Agent 执行器上限保存；当前详情返回全部消息，不做分页。

## 模块当前 Python 接口

`process_question` 是供 HTTP 路由调用的本地函数。首次调用传原问题和表结构；如果返回 `clarification_required`，调用方保存原问题、表结构与返回的 `id`，呈现 `question` 和 `options`，将所选选项键加入 `answers` 字典后再次调用。可能连续返回多次澄清。全部完成后返回 `sql_generated`、`sql`、`message`、已确认的 `clarifications` 和 `generation_attempts`；这只表示 SQL 已生成，不表示查询成功。生成或校验异常分别以 `GenerationError`、`DataError` 抛出。当前旧 `/api/questions` 路由使用单进程短期状态绑定澄清与文件、原问题；Agent 历史会话的持久化见上一节，仍未实现多用户隔离。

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
| `OUT_OF_SCOPE` | 问题超出能力范围 | "预测未来三年的销售额"（超过 6 期）或要求因果推断 | 是 | 否 | 说明边界，给 2 至 3 个可问的问题示例 |
| `NO_SUCH_FIELD` | 数据中不存在所需字段 | 问"利润率"但无成本列 | 是 | 否 | 指出缺少哪一列，建议换问法 |
| `UNSUPPORTED_FIELD` | 字段存在但不支持该计算 | 对文本列求均值 | 是 | 否 | 说明该字段支持哪些聚合 |
| `NOT_ANALYZABLE` | 问题无法解析为查询 | 与数据无关的闲聊 | 是 | 否 | 请求澄清或换问法 |
| `INSUFFICIENT_HISTORY` | 预测所需历史周期不足或序列不连续 | 不足 8 个连续周期 | 是 | 否 | 提示补充历史数据或减少步数 |
| `INVALID_ARGUMENT` | 请求参数缺失或类型错 | 缺 `file_id` | 否 | 否 | 修正请求（前端 bug） |
| `POLICY_DENIED` | 被只读策略拒绝 | 生成 `DROP TABLE` | 否 | 否 | 提示不支持写操作 |
| `TIMEOUT` | 查询或模型超时 | 超过 10 s | 否 | 是（一次） | 提示重试 |
| `EXECUTION_ERROR` | SQL 执行失败 | 类型不匹配 | 否 | 最多修复一次 | 提示已尝试修复及原因 |
| `RESOURCE_EXCEEDED` | 超出内存/行数/字节限制 | 结果超过 100 万行 | 否 | 否 | 提示收窄时间或维度 |
| `DEPENDENCY_UNAVAILABLE` | 模型或远程依赖不可达 | LLM 返回 429/5xx | 否 | 有限 | 提示稍后重试，不猜结果 |

约定：

1. 响应同时给出 `code` 与 `message`。`message` 面向用户，可随时修改；`code` 一经确定不再改动。
2. 标为拒答的错误不得返回 `rows`。返回了数据就不算拒答。
3. 空结果是正常业务结果，不用 `error`：返回 `status=success`、0 行与说明文案，例如"该时间段内无数据"。
4. 新增 `code` 需走 PR，并同步更新 `eval/` 的判定表与本文档。

`INSUFFICIENT_HISTORY` 为 M2 预测功能拟新增，待 A、B、C 确认后生效。

## M2 新增接口（部分已实现）

以下内容记录 M2 首期功能的接口方向和实现状态，具体以当前代码和文末各节为准。会话、多文件、多表比较、Excel 导入和分析报告已实现。

### 会话与历史

| 拟议接口 | 用途 | 说明 |
| --- | --- | --- |
| `POST /api/sessions` | 新建会话 | 返回 `session_id`，关联上传文件和后续问题记录 |
| `GET /api/sessions` | 会话列表 | 按身份过滤，分页返回标题、时间与文件摘要 |
| `GET /api/sessions/{session_id}` | 查看会话 | 返回消息、问题、已确认口径、SQL、结果快照摘要 |
| `DELETE /api/sessions/{session_id}` | 删除会话 | 按约定删除记录、结果快照与用户选择保存的原始数据文件 |

- 同一会话可关联多份 CSV/Excel 数据表；不再单独设置单文件 10 MB 上限，单次上传硬上限 100 MB，加入会话受会话剩余额度约束；会话原文件总量不超过 100 MB，最多 20 个数据表；当前单文件 ID 的生成和替换规则需要随会话生命周期调整。
- SQLite 只在服务器端读写，客户端不直接访问数据库文件。
- 身份识别、会话归属、保留期和备份方式待定；当前进程内的澄清状态仍按原方式工作。

### 预测（已移除）

当前版本已移除独立月度预测页面、`POST /api/forecasts/monthly` 和 Agent 预测确认流程；`datatalk/forecast.py` 与 `datatalk/forecast_data.py` 仅作为内部计算核心保留，尚未接入任何用户入口。后续将在新的深度解析图表入口中重新接入预测、回测与深度自然语言交互，届时再更新接口。

### 多表比较

- 同一会话可关联多份 CSV/Excel 数据表。提问或 API 请求需要明确所选文件及比较的指标、单位和时间范围；请求字段和响应结构待定。
- 多张数据表分别查看表结构、解析和汇总，再进行比较；不自动建立跨表字段关联，也不自动 JOIN。
- 多表请求不沿用单表 SQL 白名单直接执行，需要独立的字段映射、权限和查询校验。

### 受控 Agent 工具

- 工具清单拟包含 `get_schema`、`inspect_quality`、`select`、`aggregate`（`sum/avg/count/max/min/distinct_count`）、`calculate_duration`、`compare_aggregates`、`forecast_series` 和 `make_chart_spec`。
- 模型只能提出工具名、参数和步骤；后端校验工具白名单、字段类型、权限、执行顺序和重试预算。未知工具或错误参数直接拒绝。
- 工具结果不默认回传模型；模型出站内容仍只包含问题、必要的字段元信息和用户确认的口径。

### 手机网页与临时验收服务器

- 手机浏览器、电脑网页和后端通过同一接口通信；手机端使用同一套网页，不直接打开 SQLite 或上传文件目录。
- 当前 `http://101.37.31.227:8080` 只用于临时手机验收，供手机浏览器打开已验收的页面条目，使用合成数据，不是生产部署；验收结束后停止服务并清理上传内容。
- 未授权请求、跨用户或跨会话访问、文件替换、HTTPS、身份方式、保留期限和生产部署时间属于后续生产化事项，不在当前手机页面验收范围；手机网页适配的最低视口和浏览器范围仍待团队确认。

## 多文件会话、配额与 Excel 导入（2026-12-22）

多文件会话、100 MB / 20 个数据表配额、多表比较和 Excel `.xlsx` 导入已实现。

### 文件格式与 Excel

- 当前 `POST /api/files` 接受 `.csv` 与 `.xlsx`，单次上传请求硬上限为 100 MB；不再设置独立单文件 10 MB 上限。加入会话时不得超过会话剩余额度。
- Excel：`POST /api/files` 接受 `.xlsx`，可用查询参数 `sheet` 指定一张可见工作表；未指定时读取第一张可见工作表。响应返回 `format`、`sheet` 和可用工作表列表 `sheets`。只读取单元格值和公式缓存结果，不执行公式、宏或外部链接；加密、损坏、无法识别或超出限制的文件返回可读的 `INVALID_ARGUMENT`。原始工作簿持久保存，文件元数据保留格式和工作表选择；默认读取第一张可见工作表，隐藏工作表不会出现在可选列表中。
- 实现使用 `openpyxl==3.1.5`（已在 `requirements.txt` 固定，纯 Python，兼容现有 Python 3.10+ 环境），以只读、`data_only=True` 方式打开 `.xlsx`；不执行宏。

### 会话文件与配额（已实现）

- 同一会话可关联多份 CSV / Excel 数据表；单会话原文件总量不超过 100 MB，且最多 20 个数据表，任一达到上限即停止新增。
- 超过单次上传 100 MB 硬上限，或加入会话后超过会话剩余额度/会话总量，返回 413 `RESOURCE_EXCEEDED`；超过单会话 20 个数据表上限返回 409 `INVALID_ARGUMENT`；均不覆盖已有文件。
- 会话列表和详情返回 `files`（按 `position` 排序）、`file_count`、`total_size_bytes`、`max_files` 和 `max_bytes`。第一份文件继续作为旧接口的默认主文件；其他文件可在会话中选择分析。删除文件后释放会话配额。
- 跨会话不按文件总数设限；当前临时验收只用合成数据并在验收后清理，正式生产部署前需有全局容量、保留期和清理策略。

### 多表分析与比较（已实现）

- `POST /api/sessions/{session_id}/questions` 接受可选的 `file_id`（单个分析对象）或 `file_ids`（比较的数据表集合）；问题中也可使用文件名或“第N份文件”指定对象。未指定时默认主文件。
- 多表比较对每张表分别校验和汇总后比较，结果带来源标签；首期不做自动 JOIN 或自动合并，显式关联键的 JOIN 另行确认。
- 单文件旧接口的兼容范围保持不变；多文件路径继续沿用 SQL 只读校验和资源限制。

## 分析报告（2026-12-24，已实现）

报告将用户选择的分析结果保存为快照，保存在本地 SQLite 的 `reports` 表中。报告快照包含问题、数据来源、工作表、筛选条件、摘要、结果列与行、图表类型、提示信息和可选 SQL；不依赖会话后续变化。

| 接口 | 用途 | 说明 |
| --- | --- | --- |
| `GET /api/reports` | 已保存报告列表 | 返回 `report_id`、标题、项目数、创建时间和更新时间。 |
| `POST /api/reports` | 保存报告 | 请求体为 `{"title": "报告标题", "items": [...]}`；标题必填，最多 20 个结果。 |
| `GET /api/reports/{report_id}` | 重新打开报告 | 返回完整报告和项目快照；不存在返回 404。 |
| `DELETE /api/reports/{report_id}` | 删除报告 | 删除成功后返回 `status=deleted`。 |

- 报告保存请求只接收成功结果卡生成的快照；失败或拒答结果没有加入报告入口。
- 页面提供“加入报告”草稿状态、保存、重新打开、删除、HTML 导出和 PDF 导出。HTML 导出文件内嵌表格与图表图片；PDF 导出按当前报告页面内容生成并下载。
- 报告内容超过 10 MB 或超过 20 个结果时拒绝保存；报告 ID 和内容均由服务端生成并校验。
