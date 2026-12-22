# 历史会话（SQLite + 持久化 CSV，最多两份）

## 范围

> 当前实现仍为每个会话最多两份 CSV；2026-12-22 新增的多文件会话（单会话原文件总量 100 MB 或最多 20 个数据表，任一达到上限即拒绝新增）与 Excel 导入尚未实现，见 [需求变更汇总](需求变更汇总与实施建议.md)。

本分支按单用户、每个会话最多两份 CSV 实现历史会话的后端版本：

- 使用 SQLite 保存会话、文件元数据、用户问题和分析结果；原始 CSV 保存到服务端持久目录，不存进 SQLite。
- 每个会话有一份固定的第一份/主 CSV，可再关联一份第二份 CSV；支持分别上传、查看文件信息，以及移除第二份 CSV。
- 服务重启后可以读取历史会话，恢复一份或两份 CSV 的关联，并基于原 CSV 继续提问；待确认的 Agent 澄清状态也会保存，可在重启后继续。
- 文件缺失、内容变化或损坏时给出明确提示，不用同名文件替代原数据；第二份文件缺失时可以先移除再回到单文件分析。
- 保留现有 `/api/files`、`/api/questions`、`/api/agent/questions` 的请求和响应；历史会话响应保留旧前端使用的 `file` 字段。
- 电脑网页支持在对话页面添加第二份 CSV，并在历史会话中恢复两份文件；移除第二份文件仍需调用接口。经典 SQL 问答不会保存到历史。
- 双文件会话的提问有明确边界：当前只分析第一份主文件；明确要求比较/关联/合并两份表，或只针对第二份文件的提问，会返回 `OUT_OF_SCOPE` 错误并写入历史，不会返回主文件的“成功比较结果”。普通单表提问（包括主文件内部不同类别/状态的比较）继续执行。
- 支持两份 CSV 的记录数和同名数值列合计比较；不实现跨表关联、分组比较或预测；也不含账号系统、跨用户隔离或手机网页适配。仍按单个 uvicorn worker 运行（`--workers 1`），不实现多进程/多用户并发控制。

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
   请求不允许额外字段，客户端不能提交计划或累计口径。双表比较进入受控确认流程，普通单表问题仍使用第一份文件；详见下一节。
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

## 双文件比较的范围

网页上传主文件后，在对话页面选择“添加第二份 CSV”，再提问“比较这两张 CSV”。系统列出记录数及前 20 个同名数值列的合计选项，用户确认后分别读取两份文件并计算；两份文件的含义、单位和记录范围需由用户确认。结果和确认保存在历史会话中，可在重启后查看。

当前不支持字段映射、筛选、分组、平均值、跨表 JOIN 或自动单位转换；选择记录数或合计不表示其他指标已经实现。跨表合并和仅对第二份文件提问仍会提示不支持。意图识别基于有限规则，不保证识别所有表达；未识别的问题可能仍被当作主文件单表问题，请核对结果来源。

## 重启与文件异常

- 服务重启后，`GET /api/sessions` 和 `GET /api/sessions/{session_id}` 从 SQLite 读取历史，`files` 恢复一份或两份 CSV 的元数据、顺序和可用状态；继续提问会按主文件 `file_id` 从磁盘重新载入原始 CSV。
- 待确认澄清的计划、累计选择和令牌保存在 SQLite，服务重启后可用原 `clarification_id` 继续，直至 15 分钟过期。
- 任一文件缺失时：列表和详情仍可打开；该文件 `available=false`、`message` 说明需要重新上传，顶层 `files_available=false`、`files_message` 汇总提示。继续提问返回 404 `INVALID_ARGUMENT`，请求中明确说明是第几份 CSV 及文件名；该次失败提问会以 `error` 状态保留，之前的结果仍可查看。
- 文件内容变化或损坏时：打开会话和继续提问会校验 SHA-256，返回 409 `INVALID_ARGUMENT`，提示重新上传，不会按同名文件继续分析。
- 双文件会话中的普通单表 Agent 问题仍使用第一份/主文件；明确的双表比较先确认口径再分别计算；第二份文件缺失或损坏时，可先调用 `DELETE /api/sessions/{session_id}/files/{file_id}` 移除第二份，再继续单文件分析。第一份主文件缺失时需删除会话后重建。
- 旧 `/api/agent/questions` 仍是单进程内存澄清；它不会自动写入历史会话。需要历史记录时使用 `/api/sessions`。
- 本次不支持把缺失文件重新关联到新上传文件：第一份文件需新建会话，第二份文件可先移除原关联，再重新上传并关联。

## 测试

```powershell
.venv\Scripts\python.exe -m pytest -q tests
```

新增测试覆盖：

- `tests/test_history_store.py`：SQLite/CSV 跨 reopen 持久化、待确认消息恢复、文件缺失/哈希变化、共享文件删除策略、旧数据库 `session_files` 迁移、两份文件关联/移除、最多两份与主文件保护、跨会话共享第二份文件的删除。
- `tests/test_session_api.py`：上传持久化、会话列表/详情、问题结果持久化、连续澄清在服务重启后继续、重启后新提问、文件缺失提示、内容变化检测、删除会话、拒绝客户端计划字段、第二份 CSV 关联与查看、重启后两份文件恢复、第二份缺失提示与移除恢复、第三份/重复/缺失文件拒绝、主文件不可移除、双文件会话删除清理、双表比较口径确认、两份文件分别统计和计划器未调用、普通单表提问与主文件内部比较仍成功、只针对第二份文件的提问被拒绝。
- `tests/test_session_boundary.py`：双文件/双表比较、跨表合并、第二份文件专属提问的拒绝矩阵；单表比较、普通问题、主文件专属提问、文件名子串和同名文件的边界判断。

当前后端测试使用临时 `DATATALK_DATA_DIR`，不会在仓库中生成 SQLite 数据库或上传文件。前端测试在 `frontend/` 运行 `npm test`；运行 `npm run build` 验证类型和构建。

## 后续扩展

可进一步实现字段映射、按维度比较、筛选、单位换算和网页端移除第二份文件。比较结果应继续保存两份文件来源及口径，避免将不同含义的数据直接相加。
