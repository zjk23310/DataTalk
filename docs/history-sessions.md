# 历史会话（SQLite + 持久化 CSV，最多两份）

## 范围

本分支按单用户、每个会话最多两份 CSV 实现历史会话的后端版本：

- 使用 SQLite 保存会话、文件元数据、用户问题和分析结果；原始 CSV 保存到服务端持久目录，不存进 SQLite。
- 每个会话有一份固定的第一份/主 CSV，可再关联一份第二份 CSV；支持分别上传、查看文件信息，以及移除第二份 CSV。
- 服务重启后可以读取历史会话，恢复一份或两份 CSV 的关联，并基于原 CSV 继续提问；待确认的 Agent 澄清状态也会保存，可在重启后继续。
- 文件缺失、内容变化或损坏时给出明确提示，不用同名文件替代原数据；第二份文件缺失时可以先移除再回到单文件分析。
- 保留现有 `/api/files`、`/api/questions`、`/api/agent/questions` 的请求和响应；历史会话响应保留旧前端使用的 `file` 字段。
- 电脑网页已接入单文件历史列表、打开会话、查看结果及继续 Agent 提问；当前网页仍只使用第一份 CSV，第二份 CSV 的关联/移除尚未接入页面。经典 SQL 问答不会保存到历史。
- 双文件会话的提问有明确边界：当前只分析第一份主文件；明确要求比较/关联/合并两份表，或只针对第二份文件的提问，会返回 `OUT_OF_SCOPE` 错误并写入历史，不会返回主文件的“成功比较结果”。普通单表提问（包括主文件内部不同类别/状态的比较）继续执行。
- 本次只实现两份文件的管理，不实现跨表关联、比较计算、图表或前端页面；也不含账号系统、跨用户隔离、预测、Android 页面。仍按单个 uvicorn worker 运行（`--workers 1`），不实现多进程/多用户并发控制。

## 存储位置

默认数据目录是项目根目录下的 `uploads/`，可通过环境变量 `DATATALK_DATA_DIR` 覆盖：

```text
uploads/
├── history.sqlite3             # SQLite：文件元数据、会话、问题和结果
└── files/
    └── <file_id>.csv           # 原始 CSV，服务端持久目录
```

`uploads/` 和 `*.sqlite3` 已在 `.gitignore` 中。不要提交真实用户 CSV、上传文件或数据库文件；它们只应存在于运行时数据目录。

## SQLite 结构

- `files`：`file_id`、`filename`、`sha256`、`size_bytes`、`row_count`、`columns_json`、`warnings_json`、`created_at`。
- `sessions`：`session_id`、`title`、`file_id`（第一份/主文件兼容字段）、`created_at`、`updated_at`。
- `session_files`：`session_id`、`file_id`、`position`（0=主文件，1=第二份文件）、`created_at`；主键保证每个会话每个位置最多一份文件，`UNIQUE(session_id, file_id)` 防止重复关联。旧数据库启动时会自动把 `sessions.file_id` 补写为 `position=0` 的关联。
- `messages`：`message_id`、`session_id`、`question`、`status`、待确认状态（`clarification_id`、`clarification_rule`、`clarification_question`、`clarification_options_json`、`clarification_expires_at`、`pending_plan_json`、`answers_json`）、`result_json`、`error_code`、`error_message`、时间戳。

`messages.status` 取值为 `pending`、`clarification_required`、`success`、`error`。`pending` 表示问题已保存但分析尚未结束；服务启动时，残留的 `pending` 会被标记为“上次分析任务未完成，请重新提问”。`clarification_required` 保存了服务端计划、累计选择和一次性澄清令牌，因此服务重启后仍然有效（令牌过期时间仍为 15 分钟）。

## 接口流程

1. `POST /api/files` 上传第一份 CSV。响应保持原样，同时把原始 CSV 和文件元数据写入历史存储。
2. `POST /api/sessions`，请求体 `{"file_id":"...","title":"可选"}`，从已上传文件创建历史会话；该文件成为第一份/主文件。`title` 省略时使用文件名。
3. `POST /api/files` 上传第二份 CSV，得到第二个 `file_id`。
4. `POST /api/sessions/{session_id}/files`，请求体 `{"file_id":"..."}`，关联第二份 CSV；每个会话最多两份，重复关联或第三份返回 409。
5. `GET /api/sessions` 查看历史列表（按更新时间倒序）；`GET /api/sessions/{session_id}` 打开会话，回看问题、确认口径、结果、SQL 和来源。响应保留 `file`（主文件），新增 `files`（1 至 2 份，按 `position` 排序）、`files_available` 和 `files_message`。
6. `POST /api/sessions/{session_id}/questions` 在会话中提问：
   - 首次：`{"question":"各应用的使用时长是多少？"}`；
   - 继续澄清：`{"clarification_id":"...","choice":"Asia/Shanghai"}`。
   请求不允许额外字段，客户端不能提交 `plan`、`pending_plan`、`confirmed` 等。服务端从 SQLite 读取会话、文件和待确认状态。单文件会话行为不变；双文件会话会先检查两份 CSV 都完整可用，然后只使用第一份/主文件执行单表 Agent 分析，尚不实现跨表比较。明确指向两份文件的比较/关联/合并问题会在调用计划器前返回 `OUT_OF_SCOPE`，不生成计划、不执行查询、不返回主文件结果；只针对第二份文件的问题同样拒绝。详见下一节。
7. `DELETE /api/sessions/{session_id}/files/{file_id}` 移除第二份 CSV；只允许移除 `position=1` 的文件，第一份主文件返回 409。第二份文件缺失时也可移除，从而回到单文件会话继续分析。
8. `DELETE /api/sessions/{session_id}` 删除会话、消息和所有文件关联；仅当没有其他会话引用对应 CSV 时删除原始文件及文件元数据。

接口字段和响应示例见 [接口草案](api-draft.md#历史会话sqlite--csv单用户最小后端已实现)。

### 使用示例（PowerShell）

启动服务：

```powershell
.venv\Scripts\python.exe -m uvicorn datatalk.app:app --host 127.0.0.1 --port 8000 --workers 1
```

另开一个终端：

```powershell
# 1. 上传第一份 CSV，记录返回的 file_id
curl.exe -F "file=@data/sample_sales.csv" http://127.0.0.1:8000/api/files

# 2. 创建历史会话，记录返回的 session_id；第一份 CSV 成为主文件
curl.exe -X POST http://127.0.0.1:8000/api/sessions `
  -H "Content-Type: application/json" `
  -d '{"file_id":"<file_id>","title":"销售历史"}'

# 3. 上传第二份 CSV，记录返回的 second_file_id
curl.exe -F "file=@data/sample_time.csv" http://127.0.0.1:8000/api/files

# 4. 关联第二份 CSV
curl.exe -X POST http://127.0.0.1:8000/api/sessions/<session_id>/files `
  -H "Content-Type: application/json" `
  -d '{"file_id":"<second_file_id>"}'

# 5. 查看两份文件信息
curl.exe http://127.0.0.1:8000/api/sessions/<session_id>

# 6. 提问（当前只使用第一份主文件，不做跨表比较）
curl.exe -X POST http://127.0.0.1:8000/api/sessions/<session_id>/questions `
  -H "Content-Type: application/json" `
  -d '{"question":"已完成订单的订单金额合计是多少？"}'

# 7. 可选：移除第二份 CSV
curl.exe -X DELETE http://127.0.0.1:8000/api/sessions/<session_id>/files/<second_file_id>

# 8. 重启服务后查看/继续
curl.exe http://127.0.0.1:8000/api/sessions
curl.exe http://127.0.0.1:8000/api/sessions/<session_id>
curl.exe -X POST http://127.0.0.1:8000/api/sessions/<session_id>/questions `
  -H "Content-Type: application/json" `
  -d '{"question":"已完成订单的订单金额合计是多少？"}'
```

问题接口需要 `.env` 中配置模型服务；未配置或模型不可用时返回 `DEPENDENCY_UNAVAILABLE`，不会返回假结果。

## 双文件会话的分析边界

`POST /api/sessions/{session_id}/questions` 目前仍是单表接口。对于关联两份 CSV 的会话，接口在调用计划器之前先做一次保守的意图边界检查：

- 拒绝：问题明确提到“两份表/两个文件/两份 CSV/双表”、同时提到两份文件名、同时引用第一份和第二份、明确要求跨表关联或合并，或明确只针对第二份文件。
- 拒绝响应：HTTP 200 业务错误，`{"status":"error","code":"OUT_OF_SCOPE","message":"当前双文件会话暂不支持双表比较、跨表关联或合并...","message_id":"...","session_id":"..."}`；不包含 `rows`/`columns`/`sql`，不调用计划器，不执行主文件查询。该问题以 `error` 状态写入会话历史。
- 允许：没有明确指向两份文件的问题仍按第一份主文件走现有单表 Agent 流程；主文件内部不同类别、状态或时间范围的比较（例如“比较已完成和已取消订单的订单金额”）允许执行。
- 只针对第二份文件的问题（如“第二份 CSV 的金额”）返回 `OUT_OF_SCOPE`，提示当前接口只分析第一份主文件；可查看会话详情中的文件信息，或新建以该文件为主文件的单文件会话。
- 判定是保守的：没有明确文件/表引用、仅出现“比较”二字的问题不会被一律拒绝；“第二份的……”等无法确定指代的提问会提示明确对象。边界识别基于有限规则，不能保证覆盖所有自然语言表达；返回结果只使用主文件，用户需核对数据来源。
- 该边界是过渡保护。真正实现双表比较后，应新增独立的比较入口/模式，并只有在新的受控比较执行器可用后才放宽该预筛；现有单表 `/questions` 语义保持不变。

## 重启与文件异常

- 服务重启后，`GET /api/sessions` 和 `GET /api/sessions/{session_id}` 从 SQLite 读取历史，`files` 恢复一份或两份 CSV 的元数据、顺序和可用状态；继续提问会按主文件 `file_id` 从磁盘重新载入原始 CSV。
- 待确认澄清的计划、累计选择和令牌保存在 SQLite，服务重启后可用原 `clarification_id` 继续，直至 15 分钟过期。
- 任一文件缺失时：列表和详情仍可打开；该文件 `available=false`、`message` 说明需要重新上传，顶层 `files_available=false`、`files_message` 汇总提示。继续提问返回 404 `INVALID_ARGUMENT`，请求中明确说明是第几份 CSV 及文件名；该次失败提问会以 `error` 状态保留，之前的结果仍可查看。
- 文件内容变化或损坏时：打开会话和继续提问会校验 SHA-256，返回 409 `INVALID_ARGUMENT`，提示重新上传，不会按同名文件继续分析。
- 双文件会话的问题接口仍只做单表 Agent 分析：两份文件都完整时使用第一份/主文件；第二份文件缺失或损坏时，可先调用 `DELETE /api/sessions/{session_id}/files/{file_id}` 移除第二份，再继续单文件分析。第一份主文件缺失时需删除会话后重建。
- 旧 `/api/agent/questions` 仍是单进程内存澄清；它不会自动写入历史会话。需要历史记录时使用 `/api/sessions`。
- 本次不支持把缺失文件重新关联到新上传文件：第一份文件需新建会话，第二份文件可先移除原关联，再重新上传并关联。

## 测试

```powershell
.venv\Scripts\python.exe -m pytest -q tests
```

新增测试覆盖：

- `tests/test_history_store.py`：SQLite/CSV 跨 reopen 持久化、待确认消息恢复、文件缺失/哈希变化、共享文件删除策略、旧数据库 `session_files` 迁移、两份文件关联/移除、最多两份与主文件保护、跨会话共享第二份文件的删除。
- `tests/test_session_api.py`：上传持久化、会话列表/详情、问题结果持久化、连续澄清在服务重启后继续、重启后新提问、文件缺失提示、内容变化检测、删除会话、拒绝客户端计划字段、第二份 CSV 关联与查看、重启后两份文件恢复、第二份缺失提示与移除恢复、第三份/重复/缺失文件拒绝、主文件不可移除、双文件会话删除清理、双表比较请求被拒绝且计划器未调用、普通单表提问与主文件内部比较仍成功、只针对第二份文件的提问被拒绝。
- `tests/test_session_boundary.py`：双文件/双表比较、跨表合并、第二份文件专属提问的拒绝矩阵；单表比较、普通问题、主文件专属提问、文件名子串和同名文件的边界判断。

当前后端测试使用临时 `DATATALK_DATA_DIR`，不会在仓库中生成 SQLite 数据库或上传文件。前端测试在 `frontend/` 运行 `npm test`；运行 `npm run build` 验证类型和构建。

## 后续接入双表比较

当前会话已经把最多两份 CSV 作为独立文件关联保存，`files` 中每项有稳定的 `file_id`、`position`、`role` 和元数据。后续实现双表比较时建议按以下边界接入：

1. **接口层**：保留现有 `/api/sessions/{session_id}/questions` 的单表语义，不把双表问题塞进现有计划器。新增独立比较入口/模式，请求只引用当前会话、问题或已确认口径，不接受客户端提供的文件路径、计划或结果。
2. **两份文件分别加载**：比较前再次校验 `files` 中最多两份文件的 SHA-256 和归属；不要依赖当前 `data_service` 的单文件 `_current` 槽位。应扩展为按 `file_id` 加载/持有受控 DuckDB 数据集（或为比较请求建立两个独立数据集），分别执行各自只读查询。`sessions.file_id` 只作为主文件兼容字段，比较逻辑应读取 `session_files`/`files` 集合。
3. **分别汇总再比较**：按 CR-10 的边界，分别在两张表上执行计划得到汇总，再在应用层比较；不自动 JOIN，不自动合并为去重事实表，不把字段名相同直接视为同一口径。字段缺失、类型不一致、单位不一致、时间范围重叠等需要先澄清。
4. **计划和执行契约**：为双表定义新的受控计划/工具参数（例如明确指定每个汇总步骤使用哪一份文件、指标、分组和筛选），继续复用只读策略、资源上限和错误分类；比较结果不能由模型自由生成 SQL 跨表 JOIN。
5. **持久化**：比较问题、确认口径、两份文件的 `file_id`、两次汇总结果和比较结果需要一起保存到现有 `messages` 或新的结果结构中；历史详情应能区分单表结果和比较结果，并记录实际使用的两份文件。
6. **前端**：后续网页使用 `files`、`files_available`、`files_message` 展示两份文件，调用关联/移除接口；打开历史会话时回放比较结果。当前 `file` 字段继续保持兼容，直到前端完成迁移。
7. **验收**：分别核对两张表的独立汇总和比较结果；覆盖第二份缺失/哈希变化、字段缺失、单位不一致、日期重叠、重复/取消订单口径等异常，确认不会静默猜口径或自动 JOIN。

在比较功能实现前，当前双文件会话的 `/questions` 只使用主文件；明确指向两份文件的比较、关联或合并请求会直接返回 `OUT_OF_SCOPE`，第二份文件缺失/变化时也会明确阻止分析。这是为了保留现有单表行为，并避免把主文件结果伪装成比较结果或把两份文件静默混用。

## 网页操作

上传 CSV 后使用 Agent 提问，系统会自动创建历史会话。点击左侧“历史会话”查看列表，打开会话后可回看结果并继续提问。点击“开始新对话”仅清空当前页面并开始新的会话，不删除已保存的历史。文件缺失时仍能回看历史，但不能继续分析；过期澄清需要重新提问。经典 SQL 问答不会存入历史。

当前网页仍按单文件方式使用历史：展示和使用 `file` 主文件，尚未读取 `files` 中的第二份文件、`files_available`/`files_message` 汇总提示，也没有关联/移除第二份 CSV 的界面。两份文件的后端管理接口已经可用，前端接入属于后续工作。
