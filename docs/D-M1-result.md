# D：M1 评测结果

- 时间：2026-12-19 23:31
- 模型：`deepseek-v4-flash`
- 数据：`data/sample_sales.csv`，12 行、8 列
- 环境：Windows，Python 3.11.9， `requirements.txt`
- 服务：`datatalk.app:app`，单 worker，地址 `http://127.0.0.1:8000`

## 运行方式

启动服务后另开终端执行评测：

```powershell
.\.venv\Scripts\python.exe -m uvicorn datatalk.app:app --host 127.0.0.1 --port 8000 --workers 1
.\.venv\Scripts\python.exe eval\run_eval.py --base-url http://127.0.0.1:8000 --limit 5
.\.venv\Scripts\python.exe eval\run_eval.py --base-url http://127.0.0.1:8000
.\.venv\Scripts\python.exe eval\run_eval.py --suite clarify --base-url http://127.0.0.1:8000
```

运行结果与耗时由脚本记录在 `eval/results/`。

## 结果

| 时间 | 套件 | 范围 | 通过 | 结果文件 |
| --- | --- | --- | --- | --- |
| 23:09 | questions | 前 5 题 | 5/5 | `eval/results/20261219-2309-questions-RUN.json` |
| 23:12 | questions | 31 题 | 15/31（48.4%） | `eval/results/20261219-2312-questions-RUN.json` |
| 23:13 | clarify | 13 条 | 7/13 | `eval/results/20261219-2313-clarify-RUN.json` |
| 23:25 | questions | 31 题 | 19/31（61.3%） | `eval/results/20261219-2325-questions-RUN.json` |
| 23:31 | clarify | 13 条 | 9/13 | `eval/results/20261219-2331-clarify-RUN.json` |

23:12 与 23:13 为第一次运行。调整测试题和评测脚本后于 23:25、23:31 重跑。

## 本次对测试集与评测脚本的调整

- `eval/run_eval.py` 的 `http_json` 在收到非 2xx 响应时读取并解析响应体，保留 `status`、`code`、`message`，并记录 `http_status`。此前这几类错误只显示为 code 为空。
- Q21、Q22、Q24、Q25 的问题补上「已完成订单」，原题未说明订单状态，标准答案却按已完成订单计算。
- N01、N02 补上「已完成订单」，使这两条只检验字段值归一和空结果，不混入订单状态歧义。
- Q11、Q14 至 Q17、Q23 未改。这些题目已写明「含取消」「仅已完成」，保留原样，由系统改进识别。

调整后，31 题通过数由 15 增至 19，新增通过 Q21、Q22、Q24、Q25；澄清集通过数由 7 增至 9，新增通过 N01、N02。

## 剩余失败

31 题共失败 12 题：

| 类别 | 题号 | 现象 | 原因或归属 |
| --- | --- | --- | --- |
| 地区名不一致 | Q09、Q13 | 查询返回空，未匹配 370、418 | SQL 使用 `'华东地区'`、`'华北地区'`，数据中为 `华东`、`华北`；模型没有做值归一 |
| 澄清误触发 | Q11、Q14 至 Q17、Q23 | 本应直接回答，却返回 `clarification_required` | 题目已写「含取消」「仅已完成」，现有澄清规则只识别「已完成订单」「已取消订单」「全部订单」等写法 |
| 拒答错误码不符 | Q27、Q29、Q30 | 按错误码判定为不通过，code 为 `DEPENDENCY_UNAVAILABLE` | 模型给出的 SQL 无法使用或字段缺失时，提问接口把 `GenerationError` 统一映射为依赖不可用；应按情况归为 `NO_SUCH_FIELD`、`OUT_OF_SCOPE` 或 `NOT_ANALYZABLE` |
| 应拒答却先澄清 | Q28 | 返回 `clarification_required` | 「预测明年 1 月销售额」应先按能力边界拒答，而不是先澄清订单状态 |

澄清集共失败 4 条：C04、C05、C07、C10。对应排序指标、排名粒度、客单价分母、贡献口径四类歧义，当前澄清规则尚未实现。正向召回为 6/10，负向 3 条全部通过。

## 对照计划门槛

| 里程碑 | 要求 | 本次结果 |
| --- | --- | --- |
| M1 基础跑通 | 上传 CSV 后能解析入库；一条中文问题经 SQL 与 DuckDB 返回结果；结果与 SQL 可展示；`--limit 5` 至少 1 题通过 | 上传、提问、查询链路已通，前 5 题 5/5 通过。结果与 SQL 目前通过接口和 `/docs` 查看，前端尚未交付 |
| M2 整体定稿 | 31 题不少于 25；正向澄清不少于 8；负向不得误澄清；安全用例执行完毕 | 当前 31 题 19，正向澄清 6/10，负向 0 误澄清。安全用例由 B 的测试覆盖，本次未在评测脚本中执行 |

## 后续工作

- A：扩展澄清规则，识别「仅已完成」「含取消」等写法；增加四类歧义或至少先补两类以达到正向召回 8/10；修正提问接口的错误码分类；把能力边界拒答放在澄清之前；处理地区名归一。
- C：完成前端后，再补一次界面层面的展示验证。
- D：A 修复后重跑 31 题与澄清集并更新结果；继续准备 12/23 的 slides、12/27 的方案比较与 12/29 的冻结记录。
