# 历史会话（SQLite + 持久化 CSV / Excel，多文件）

## 范围

> 单会话最多关联 20 个数据表，原文件总量不超过 100 MB；单次上传硬上限 100 MB。支持 `.csv` 与 `.xlsx`；Excel 默认读取第一张可见工作表，上传时可用 `sheet` 参数指定工作表，公式只读取缓存值，不执行宏或外部链接。
>
> 验收状态：单会话原文件总量 100 MB 上限和最多 20 个数据表上限此前已通过手动验收。

后端按单用户、多文件会话实现：

- 使用 SQLite 保存会话、文件元数据、用户问题和分析结果；原始 CSV / Excel 保存到服务端持久目录，不存进 SQLite。文件记录包含 `format`、`sheet` 和可用工作表列表 `sheets`，会话恢复时按原格式和所选工作表重新读取。
- 每个会话有一份固定的第一份/主数据表，可关联更多数据表（最多 20 份）；支持分别上传、查看文件信息、选择分析对象以及移除主文件以外的数据表。
- 会话原文件总量不超过 100 MB；创建会话或添加文件时校验剩余额度，超过时返回 413 `RESOURCE_EXCEEDED`，超过 20 个数据表返回 409 `INVALID_ARGUMENT`。移除文件后释放配额。
- 服务重启后可以读取历史会话，恢复多份数据表的关联和配额状态，并基于原数据文件继续提问；待确认的 Agent 澄清状态也会保存，包括待分析的目标文件。
- 文件缺失、内容变化或损坏时给出明确提示，不用同名文件替代原数据；非主文件缺失时可以先移除，再继续分析其余数据表。
- 保留现有 `/api/files`、`/api/questions`、`/api/agent/questions` 的请求和响应；历史会话响应保留旧前端使用的 `file` 字段。
- 电脑网页支持在对话页面添加多份数据表、切换当前分析对象、比较全部数据表，并在历史会话中恢复文件列表；经典 SQL 问答不会保存到历史。
- 支持指定会话内任一数据表进行单表分析；多表比较支持记录数、所有数据表共有的同名数值列合计，以及 `Name` / `Duration` 格式的按应用时长比较；不支持跨表关联、自动合并或任意分组比较。也不含账号系统、跨用户隔离或手机网页适配。仍按单个 uvicorn worker 运行（`--workers 1`）。

## 存储位置

默认数据目录是项目根目录下的 `uploads/`，可通过环境变量 `DATATALK_DATA_DIR` 覆盖：

```text
uploads/
├── history.sqlite3             # SQLite：文件元数据、会话、问题、结果和报告
└── files/
    ├── <file_id>.csv           # 原始 CSV，服务端持久目录
    └── <file_id>.xlsx          # 原始 Excel 工作簿，服务端持久目录
```

`uploads/` 和 `*.sqlite3` 已在 `.gitignore` 中。不要提交真实用户数据文件、上传文件或数据库文件；它们只应存在于运行时数据目录。

## SQLite 结构

- `files`：`file_id`、`filename`、`sha256`、`size_bytes`、`row_count`、`columns_json`、`warnings_json`、`created_at`。
- `sessions`：`session_id`、`title`、`file_id`（第一份/主文件兼容字段）、`current_context_message_id`（当前有效分析上下文，可为空）、`created_at`、`updated_at`。
- `session_files`：`session_id`、`file_id`、`position`（0=主文件，1 起为其他数据表，按顺序排列）、`created_at`；主键保证每个会话每个位置最多一份文件，`UNIQUE(session_id, file_id)` 防止重复关联。旧数据库启动时会自动把 `sessions.file_id` 补写为 `position=0` 的关联，并迁移原先只允许 0/1 的位置约束。
- `messages`：`message_id`、`session_id`、`question`、`status`、待确认状态（`clarification_id`、`clarification_rule`、`clarification_question`、`clarification_options_json`、`clarification_expires_at`、`clarification_file_id`、`pending_plan_json`、`answers_json`）、`file_id`、`context_json`（成功后保存的紧凑分析上下文）、`question_context_json`（该轮使用/引用的上下文与关系）、`result_json`、`error_code`、`error_message`、时间戳。
- `reports`：`report_id`、`title`、`item_count`、`items_json`、`created_at`、`updated_at`；保存用户从成功结果卡加入报告的分析结果快照，重新打开和导出时不依赖会话后续变化。

`messages.status` 取值为 `pending`、`clarification_required`、`success`、`error`。`pending` 表示问题已保存但分析尚未结束；服务启动时，残留的 `pending` 会被标记为“上次分析任务未完成，请重新提问”。`clarification_required` 保存了服务端计划、累计选择和一次性澄清令牌，因此服务重启后仍然有效（令牌过期时间仍为 15 分钟）。

## 接口流程

1. `POST /api/files` 上传 CSV 或 Excel (.xlsx)，单次请求硬上限 100 MB。响应保持原样，同时把原始数据文件和文件元数据写入历史存储。
2. `POST /api/sessions`，请求体 `{"file_id":"...","title":"可选"}`，从已上传文件创建历史会话；该文件成为第一份/主文件。`title` 省略时使用文件名。
3. `POST /api/files` 上传更多数据表，得到各自的 `file_id`。
4. `POST /api/sessions/{session_id}/files`，请求体 `{"file_id":"..."}`，关联数据表；重复关联返回 409，超过 20 个返回 409，累计超过 100 MB 返回 413。
5. `GET /api/sessions` 查看历史列表（按更新时间倒序）；`GET /api/sessions/{session_id}` 打开会话，回看问题、确认口径、结果、SQL 和来源。响应保留 `file`（主文件），并返回 `files`（1 至 20 份，按 `position` 排序）、`files_available`、`files_message`、`file_count`、`total_size_bytes`、`max_files` 和 `max_bytes`。顶层 `context` 返回当前有效分析上下文（或 `null`）；每条消息包含 `file_id`、`context`、`context_used`。
6. `POST /api/sessions/{session_id}/questions` 在会话中提问：
   - 首次：`{"question":"各应用的使用时长是多少？","file_id":"可选，指定单个分析对象"}`；
   - 连续追问：`{"question":"再按销售地区统计"}` 或沿用原 `file_id` 字段；服务端自动读取当前会话上下文；
   - 历史引用：`{"question":"回到第一次查询的统计口径"}`、`{"question":"只看刚才最高的那个类别"}`；
   - 比较：`{"question":"比较这些数据表","file_ids":["...","..."]}`，或直接在问题中使用文件名 / “第N份文件” / “比较所有数据表”；
   - 继续澄清：`{"clarification_id":"...","choice":"Asia/Shanghai"}`。
   请求不允许客户端提交计划或累计口径。未指定时普通单表新问题默认使用第一份主文件；连续追问继承当前有效上下文。自然语言明确指定文件名/第 N 张表时优先于请求中的 `file_id`。多文件比较进入受控确认流程，并保持原有独立语义。上下文细节见 [A 模块上下文](A-conversation-context.md)。
7. `DELETE /api/sessions/{session_id}/files/{file_id}` 移除主文件以外的数据表，并重新整理 `position`、释放会话配额；第一份主文件返回 409。文件缺失时也可移除关联。
8. `DELETE /api/sessions/{session_id}` 删除会话、消息和所有文件关联；仅当没有其他会话引用对应数据文件时删除原始文件及文件元数据。

接口字段和响应示例见 [接口草案](api-draft.md#历史会话sqlite--数据文件单用户最小后端已实现)。

### 使用示例（PowerShell）

启动服务：

```powershell
.venv\Scripts\python.exe -m uvicorn datatalk.app:app --host 127.0.0.1 --port 8000 --workers 1
```

另开一个终端：

```powershell
# 1. 上传第一份数据文件，记录返回的 file_id
curl.exe -F "file=@data/sample_sales.csv" http://127.0.0.1:8000/api/files

# 2. 创建历史会话，记录返回的 session_id；第一份数据表成为主文件
curl.exe -X POST http://127.0.0.1:8000/api/sessions `
  -H "Content-Type: application/json" `
  -d '{"file_id":"<file_id>","title":"销售历史"}'

# 3. 上传更多数据表，记录返回的 file_id
curl.exe -F "file=@data/sample_time.csv" http://127.0.0.1:8000/api/files

# 4. 关联更多数据表（最多 20 个，累计不超过 100 MB）
curl.exe -X POST http://127.0.0.1:8000/api/sessions/<session_id>/files `
  -H "Content-Type: application/json" `
  -d '{"file_id":"<second_file_id>"}'

# 5. 查看两份文件信息
curl.exe http://127.0.0.1:8000/api/sessions/<session_id>

# 6. 提问（新问题默认分析主文件；连续追问继承当前上下文；可传 file_id 指定数据表或 file_ids 比较）
curl.exe -X POST http://127.0.0.1:8000/api/sessions/<session_id>/questions `
  -H "Content-Type: application/json" `
  -d '{"question":"已完成订单的订单金额合计是多少？"}'

# 7. 可选：移除主文件以外的数据表
curl.exe -X DELETE http://127.0.0.1:8000/api/sessions/<session_id>/files/<second_file_id>

# 8. 重启服务后查看/继续
curl.exe http://127.0.0.1:8000/api/sessions
curl.exe http://127.0.0.1:8000/api/sessions/<session_id>
curl.exe -X POST http://127.0.0.1:8000/api/sessions/<session_id>/questions `
  -H "Content-Type: application/json" `
  -d '{"question":"已完成订单的订单金额合计是多少？"}'
```

问题接口需要 `.env` 中配置模型服务；未配置或模型不可用时返回 `DEPENDENCY_UNAVAILABLE`，不会返回假结果。

## 多文件分析与比较的范围

网页上传主文件后，在对话页面添加更多数据表，可选择其中一个数据表提问，或点击“比较全部数据表”/提问“比较所有数据表”。系统列出记录数及所有数据表共有的前 20 个同名数值列合计选项，用户确认后分别读取各文件计算；各数据表的含义、单位和记录范围需由用户确认。结果和确认保存在历史会话中，可在重启后查看。

多份数据表均含 `Name` 和 `Duration` 且时长为 `时:分:秒` 时，可按 `Process` 或 `Name` 分组比较各文件的应用使用时长，结果包含各文件累计值及相对第一份的差值。该路径使用本地计算，不生成 SQL，不合并重叠记录，也不能推断变化原因。

多表比较本身当前仍不支持字段映射、筛选、分组、平均值、跨表 JOIN 或自动单位转换；选择记录数或合计不表示其他指标已经实现。意图识别基于有限规则，不保证识别所有表达；未识别的单表问题可能仍被当作默认主文件新问题，请核对结果来源。单表连续追问、历史引用和上下文修改支持 Agent 计划和 B 的结构化分析范围，详见 [A 模块上下文](A-conversation-context.md)。

## 重启与文件异常

- 服务重启后，`GET /api/sessions` 和 `GET /api/sessions/{session_id}` 从 SQLite 读取历史，`files` 恢复多份数据表的元数据（含格式和工作表）、顺序、可用状态以及 `total_size_bytes`；当前上下文指针、历史上下文快照和每条消息的上下文使用记录一并恢复。继续提问会按上下文、`file_id` 或问题指定的数据表从磁盘重新载入原始数据文件。
- 待确认澄清的计划、累计选择、目标数据表和令牌保存在 SQLite，服务重启后可用原 `clarification_id` 继续，直至 15 分钟过期；澄清中的消息不会覆盖最后一次成功上下文。
- 任一文件缺失时：列表和详情仍可打开；该文件 `available=false`、`message` 说明需要重新上传，顶层 `files_available=false`、`files_message` 汇总提示。单表提问需要所有会话文件可用；比较只检查所选数据表。失败提问会以 `error` 状态保留，之前的结果仍可查看。
- 文件内容变化或损坏时：打开会话和继续提问会校验 SHA-256，返回 409 `INVALID_ARGUMENT`，提示重新上传，不会按同名文件继续分析。
- 多文件会话中的普通单表 Agent 新问题默认使用第一份/主文件，也可通过 `file_id` 或问题内容选择其他数据表；连续追问则按当前有效上下文的数据源继续，自然语言明确指定表时覆盖旧上下文。多表比较先确认口径再分别计算。非主文件缺失或损坏时，可先调用 `DELETE /api/sessions/{session_id}/files/{file_id}` 移除，再继续分析其他数据表；移除当前上下文依赖的文件会清空当前上下文指针。第一份主文件缺失时需删除会话后重建。
- 旧 `/api/agent/questions` 仍是单进程内存澄清；它不会自动写入历史会话。需要历史记录时使用 `/api/sessions`。
- 不支持把缺失文件重新关联到新上传文件：第一份文件需新建会话，其他文件可先移除原关联，再重新上传并关联。

## 测试

```powershell
.venv\Scripts\python.exe -m pytest -q tests
```

新增测试覆盖：

- `tests/test_history_store.py`：SQLite/原始文件跨 reopen 持久化、待确认消息恢复、文件缺失/哈希变化、共享文件删除策略、旧数据库 `session_files` 迁移、多文件关联/移除、主文件保护、跨会话共享文件的删除。
- `tests/test_session_api.py`：上传持久化、会话列表/详情、问题结果持久化、连续澄清在服务重启后继续、重启后新提问、文件缺失提示、内容变化检测、删除会话、拒绝客户端计划字段、多文件关联与查看、重启后多文件恢复、非主文件缺失提示与移除恢复、重复/缺失文件拒绝、主文件不可移除、多文件会话删除清理、多表比较口径确认、各文件分别统计和计划器未调用、指定数据表提问、普通单表提问与主文件内部比较仍成功。
- `tests/test_report_api.py`：报告创建、列表、读取、删除、重启持久化和空内容校验。
- `tests/test_session_boundary.py`：旧双文件问题边界函数，以及新增的按文件名/序号/`file_id` 解析分析目标和多表比较意图的规则。
- `tests/test_conversation_context.py`、`tests/test_session_context.py`：上下文快照、继承/修改/重置、历史引用与歧义、结果值引用、长会话、会话隔离与重启恢复、多文件切换、澄清不覆盖、文件变化/删除、Agent 转入月度分析、同名文件与筛选值来源。详见 [A 模块上下文](A-conversation-context.md#10-测试方法与实际结果)。

当前后端测试使用临时 `DATATALK_DATA_DIR`，不会在仓库中生成 SQLite 数据库或上传文件。前端测试在 `frontend/` 运行 `npm test`；运行 `npm run build` 验证类型和构建。

## 后续扩展

可进一步实现字段映射、按维度比较、筛选和单位换算。比较结果应继续保存两份文件来源及口径，避免将不同含义的数据直接相加。
