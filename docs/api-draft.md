# 接口草案

> 本文件是联调用的初始约定，不代表接口已经实现。字段、状态码和图表格式由前后端共同确认。

## 上传数据

`POST /api/files`，使用 `multipart/form-data` 上传字段 `file`。

成功响应示例：

```json
{
  "file_id": "file-001",
  "filename": "sample_sales.csv",
  "row_count": 12,
  "columns": [
    {"name": "订单编号", "type": "string"},
    {"name": "订单金额", "type": "number"}
  ]
}
```

## 提问

`POST /api/questions`，提交 `file_id` 和 `question`；如用户正在回答澄清，还需提供先前的 `clarification_id` 和选择。具体字段由联调时确定。

响应统一使用 `status` 区分：

- `clarification_required`：包含待确认问题、可选项及澄清标识。
- `success`：包含结果列、行、SQL、数据来源、筛选条件与可选图表类型。
- `error`：包含稳定错误代码及可读提示；不能将错误展示为查询成功。

澄清信息要与原始问题关联，避免用户确认后丢失上下文。结果展示行数、请求超时及具体状态码需在实现时明确，并纳入测试。

## 模块当前 Python 接口

`process_question` 是本地函数，并非已经实现的 HTTP 路由。首次调用传原问题和表结构；如果返回 `clarification_required`，调用方保存原问题、表结构与返回的 `id`，呈现 `question` 和 `options`，将所选选项键加入 `answers` 字典后再次调用。可能连续返回多次澄清。全部完成后返回 `sql_generated`、`sql`、`message` 和已确认的 `clarifications`；这只表示 SQL 已生成，不表示查询成功。生成异常以 `GenerationError` 抛出。HTTP 会话存储、澄清标识与防止跨会话串用仍需在联调时设计。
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
| `EXECUTION_ERROR` | SQL 执行失败 | 类型不匹配 | 否 | 是（≤2 次） | 提示已尝试修复及原因 |
| `RESOURCE_EXCEEDED` | 超出内存/行数/字节限制 | 结果超过 100 万行 | 否 | 否 | 提示收窄时间或维度 |
| `DEPENDENCY_UNAVAILABLE` | 模型或远程依赖不可达 | LLM 返回 429/5xx | 否 | 有限 | 提示稍后重试，不猜结果 |

约定：

1. 响应同时给出 `code` 与 `message`。`message` 面向用户，可随时修改；`code` 一经确定不再改动。
2. 拒答类错误（前四个）不得返回 `rows`。返回了数据就不算拒答。
3. 空结果是正常业务结果，不用 `error`：返回 `status=success`、0 行与说明文案，例如"该时间段内无数据"。
4. 新增 `code` 需走 PR，并同步更新 `eval/` 的判定表与本文档。
