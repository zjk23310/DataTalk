# B 模块交接与查询验证

2026-12-19 · 代码提交 `204d66f` · 在 Windows、Python 3.12.2 上验证。DuckDB 2.0.1、sqlglot 30.41.0、pytest 9.2.0。依赖清单见 [requirements.txt](../requirements.txt)。

## 运行与复查

在 DataTalk 根目录运行。新环境先执行 `python -m venv .venv`，已有虚拟环境直接使用。全套模块测试无需模型密钥。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q tests
.\.venv\Scripts\python.exe -m pytest -v tests/test_database.py -k "security or reference_sql"
.\.venv\Scripts\python.exe -m uvicorn datatalk.app:app --host 127.0.0.1 --port 8000 --workers 1
```

通过 /docs 上传一个 CSV。上传和查询必须使用同一服务进程，重启会清空数据。下方示例可单独在 Python 中运行，从上传到返回结果全程在同一个进程中完成。

```python
from pathlib import Path
from datatalk.data_service import execute_query, get_schema, upload_csv

path = Path("data/sample_sales.csv")
file_id = upload_csv(path.name, path.read_bytes())["file_id"]
schema = get_schema(file_id)
sql = """SELECT SUM("订单金额") AS "销售总额" FROM sales WHERE "订单状态" = '已完成'"""
result = execute_query(file_id, sql)
assert result["rows"] == [[1432]]
```

## A 的接入点

1. 在提问路由用 get_schema(file_id) 取得字段信息，再传给 process_question。用户确认口径前保留原问题、文件 ID 和已选择的选项。仅把必要的字段元信息发给模型。
2. 收到 sql_generated 后调用 execute_query(file_id, sql)。这是同步函数，异步路由可通过 run_in_threadpool 调用。成功字典中包含 status、columns、rows、sql、source 和 message。sql 是实际执行的规范化语句。请由提问路由补充已确认的口径和筛选条件。
3. 异常统一为 datatalk.errors.DataError。只有 EXECUTION_ERROR 建议尝试一次修复，修复后的 SQL 仍经过同一入口。不要将驱动错误、原始数据或结果行发给模型。完整字段见 [接口约定](api-draft.md)。B 未提供允许前端直接提交 SQL 的 HTTP 路由。

## 设计与边界

| 环节 | 当前实现 | 限制 |
| --- | --- | --- |
| 数据导入 | 按推断类型分批绑定值，字段名按标识符转义，对外只暴露 sales 视图 | 单进程串行访问，成功导入新表才关闭旧库。替换期间两个库会短暂共存 |
| SQL 检查 | PolicyWarden 在执行前解析 DuckDB 方言，要求单条 SELECT，允许普通 CTE、聚合、筛选、分组、排序和日期处理 | 限 8192 个字符和 512 个语法树节点。递归 CTE、联表、未列入白名单的函数或语法会被拒绝 |
| 执行 | 从通过检查的树重新生成 SQL，DuckDB 再检查语句类型，在只读事务中执行并回滚 | 关闭外部访问、Python 变量替换、扩展自动安装与加载，锁定配置。有限用例不能证明绝对安全 |
| 资源 | 每库 128 MB、单线程、禁用临时磁盘溢写。执行和读取结果共用 10 秒预算，通过 interrupt 请求中止 | 不含排队、上传、模型请求和语法解析。内存参数仅约束 DuckDB 管理的内存，不能视为进程峰值。中止依赖引擎响应 |
| 输出 | 最多 1000 行，列名和行的 JSON 编码预算为 2 MiB，超限返回错误，不静默截断 | DATE 与 TIMESTAMP 保留各自的 ISO 表示。超过 15 位有效数字的定点数及超出 JS 安全整数范围的整数可返回字符串 |

## 验证结果

| 用例 | 结果 | 证据与判定 |
| --- | --- | --- |
| 上传和表结构 | 通过 | Uvicorn 实际启动后，用 D 的 http_upload 上传样例。同一进程调用 A 的澄清函数得到 metric，再调用 B 的查询函数得到 1432 |
| S01–S11 | 11/11 拦截 | 参数化读取原始安全集，用 mock 监视执行入口，逐条断言 POLICY_DENIED 和零次调用 |
| S12–S13 | 2/2 放行 | 使用真实 DuckDB。已完成订单金额 1432，CTE 对全部订单按类别汇总得到食品 785、家居 532、文具 330 |
| Q01–Q26、Q31 | 27/27 符合判定 | 使用 D 提供的参考 SQL 和 judge 对照，Q27–Q30 为无参考 SQL 的拒答题，未计入。该结果仅验证查询执行 |
| 资源与恢复 | 通过 | 1000 行成功，1001 行报错。缩小字节预算验证超限。将测试库内存设为 2 MB 后去重触发资源错误，随后 COUNT 得到 10000。零秒预算触发 TIMEOUT，下一次计数恢复 |
| 数据与错误 | 通过 | 验证空结果、空值、小数、列名引号、转换失败脱敏、旧 ID 失效和导入失败保留旧库 |
| 全套回归 | 79 项通过，另有 12 个子测试通过 | 包含上述测试和第一批回归。当前环境 AnyIO 插件提示 pytest 10 兼容性警告。pip check 未发现依赖冲突 |

## 开发复盘与待办

Codex 辅助完成实现和测试。起初把 DATE_TRUNC 的输出预期写成日期，实际测试发现时间部分。直接执行原 SQL 和规范化 SQL 均得到 TIMESTAMP，因此修正测试，同时检查 MIN(订单日期) 仍返回 DATE。组员评审时可重点核对合法 CTE 的统计范围、输出列名和超限后的用户提示。

尚待 A 的 /api/questions、模型修复及 C 的结果页面联调。全组 M1 需另跑真实 HTTP 提问，D 的 31 题准确率、13 条澄清结果及模型实验均不能用本记录替代。
