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
