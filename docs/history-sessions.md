# 历史会话（SQLite + 持久化 CSV）

## 范围

本分支按单用户、每个会话一份 CSV 实现历史会话的最小版本：

- 使用 SQLite 保存会话、文件元数据、用户问题和分析结果；原始 CSV 保存到服务端持久目录，不存进 SQLite。
- 服务重启后可以读取历史会话，并基于原 CSV 继续提问；待确认的 Agent 澄清状态也会保存，可在重启后继续。
- 文件缺失、内容变化或损坏时给出明确提示，不用同名文件替代原数据。
- 保留现有 `/api/files`、`/api/questions`、`/api/agent/questions` 的请求和响应。
- 电脑网页支持历史列表、打开会话、查看结果及继续 Agent 提问。经典 SQL 问答不会保存到历史；打开历史会话后只能使用 Agent。
- 本次不含账号系统、跨用户隔离、多表比较、预测、Android 页面；仍按单个 uvicorn worker 运行（`--workers 1`），不实现多进程/多用户并发控制。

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
- `sessions`：`session_id`、`title`、`file_id`、`created_at`、`updated_at`。
- `messages`：`message_id`、`session_id`、`question`、`status`、待确认状态（`clarification_id`、`clarification_rule`、`clarification_question`、`clarification_options_json`、`clarification_expires_at`、`pending_plan_json`、`answers_json`）、`result_json`、`error_code`、`error_message`、时间戳。

`messages.status` 取值为 `pending`、`clarification_required`、`success`、`error`。`pending` 表示问题已保存但分析尚未结束；服务启动时，残留的 `pending` 会被标记为“上次分析任务未完成，请重新提问”。`clarification_required` 保存了服务端计划、累计选择和一次性澄清令牌，因此服务重启后仍然有效（令牌过期时间仍为 15 分钟）。

## 接口流程

1. `POST /api/files` 上传 CSV。响应保持原样，同时把原始 CSV 和文件元数据写入历史存储。
2. `POST /api/sessions`，请求体 `{"file_id":"...","title":"可选"}`，从已上传文件创建历史会话；`title` 省略时使用文件名。
3. `GET /api/sessions` 查看历史列表（按更新时间倒序）；`GET /api/sessions/{session_id}` 打开会话，回看问题、确认口径、结果、SQL 和来源。
4. `POST /api/sessions/{session_id}/questions` 在会话中提问：
   - 首次：`{"question":"各应用的使用时长是多少？"}`；
   - 继续澄清：`{"clarification_id":"...","choice":"Asia/Shanghai"}`。
   请求不允许额外字段，客户端不能提交 `plan`、`pending_plan`、`confirmed` 等。服务端从 SQLite 读取会话、文件和待确认状态。
5. `DELETE /api/sessions/{session_id}` 删除会话和消息；仅当没有其他会话引用同一 CSV 时删除原始文件及文件元数据。

接口字段和响应示例见 [接口草案](api-draft.md#历史会话sqlite--csv单用户最小后端已实现)。

### 使用示例（PowerShell）

启动服务：

```powershell
.venv\Scripts\python.exe -m uvicorn datatalk.app:app --host 127.0.0.1 --port 8000 --workers 1
```

另开一个终端：

```powershell
# 1. 上传 CSV，记录返回的 file_id
curl.exe -F "file=@data/sample_sales.csv" http://127.0.0.1:8000/api/files

# 2. 创建历史会话，记录返回的 session_id
curl.exe -X POST http://127.0.0.1:8000/api/sessions `
  -H "Content-Type: application/json" `
  -d '{"file_id":"<file_id>","title":"销售历史"}'

# 3. 提问（需要可用的模型配置）
curl.exe -X POST http://127.0.0.1:8000/api/sessions/<session_id>/questions `
  -H "Content-Type: application/json" `
  -d '{"question":"已完成订单的订单金额合计是多少？"}'

# 4. 重启服务后查看/继续
curl.exe http://127.0.0.1:8000/api/sessions
curl.exe http://127.0.0.1:8000/api/sessions/<session_id>
curl.exe -X POST http://127.0.0.1:8000/api/sessions/<session_id>/questions `
  -H "Content-Type: application/json" `
  -d '{"question":"各商品类别的订单金额合计是多少？"}'
```

问题接口需要 `.env` 中配置模型服务；未配置或模型不可用时返回 `DEPENDENCY_UNAVAILABLE`，不会返回假结果。

## 重启与文件异常

- 服务重启后，`GET /api/sessions` 和 `GET /api/sessions/{session_id}` 从 SQLite 读取历史；会话中的 CSV 还在时，继续提问会按关联的 `file_id` 从磁盘重新载入原始 CSV。
- 待确认澄清的计划、累计选择和令牌保存在 SQLite，服务重启后可用原 `clarification_id` 继续，直至 15 分钟过期。
- 文件缺失时：列表和详情仍可打开，`file.available=false`，`file.message` 说明需要重新上传；继续提问返回 404 `INVALID_ARGUMENT`。该次失败提问会以 `error` 状态保留，之前的结果仍可查看。
- 文件内容变化或损坏时：打开会话和继续提问会校验 SHA-256，返回 409 `INVALID_ARGUMENT`，提示重新上传，不会按同名文件继续分析。
- 旧 `/api/agent/questions` 仍是单进程内存澄清；它不会自动写入历史会话。需要历史记录时使用 `/api/sessions`。
- 本次不支持把缺失文件重新关联到新上传文件：重新上传 CSV 后创建新会话即可。

## 测试

```powershell
.venv\Scripts\python.exe -m pytest -q tests
```

新增测试覆盖：

- `tests/test_history_store.py`：SQLite/CSV 跨 reopen 持久化、待确认消息恢复、文件缺失/哈希变化、共享文件删除策略。
- `tests/test_session_api.py`：上传持久化、会话列表/详情、问题结果持久化、连续澄清在服务重启后继续、重启后新提问、文件缺失提示、内容变化检测、删除会话、拒绝客户端计划字段。

当前后端测试使用临时 `DATATALK_DATA_DIR`，不会在仓库中生成 SQLite 数据库或上传文件。前端测试在 `frontend/` 运行 `npm test`；运行 `npm run build` 验证类型和构建。

## 网页操作

上传 CSV 后使用 Agent 提问，系统会自动创建历史会话。点击左侧“历史会话”查看列表，打开会话后可回看结果并继续提问。点击“开始新对话”仅清空当前页面并开始新的会话，不删除已保存的历史。文件缺失时仍能回看历史，但不能继续分析；过期澄清需要重新提问。经典 SQL 问答不会存入历史。
