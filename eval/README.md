# eval：评测与实验

本目录是分工 D 的产出，包含测试集、标准答案、判定口径与结果归档。

## 目录

```
eval/
├── questions.csv            31 题查询正确性，含标准答案与参考 SQL
├── questions_sales_rich.csv 15 题，sales_rich 新销售数据
├── questions_sales_edge_cases.csv 14 题，sales_edge_cases 边界数据
├── questions_sales_volume_5000.csv 10 题，sales_volume_5000 大数据集
├── clarification.csv        13 条口径澄清，10 条应澄清、3 条不应澄清
├── security_cases.csv       13 条只读沙箱用例，11 条应拒绝、2 条合法对照
├── time_questions_duration.csv 8 题，已有时长结构
├── time_questions_interval.csv 10 题，开始/结束时间结构
├── file_quota_cases.md      文件大小与会话配额评测用例
├── make_quota_fixtures.py    生成大文件配额评测 fixture
├── excel_cases.md            Excel 工作簿导入评测用例
├── interactive_analysis_cases.md 复杂查询、连续提问、下钻、图表与报告评测用例
├── multi_table_cases.md      多表比较用例与独立标准答案
├── agent_tool_cases.md       Agent 工具选择与参数澄清用例
├── fixtures/                固定输入（异常输入；multi_table 下为多表比较固定输入）
├── run_eval.py              评测脚本，支持自检与真实调用
├── results/                 每次运行的结果，随仓库提交
└── README.md                本文件
```

术语说明： fixture -> 预先生成、每次测试复用同一份的固定输入文件，即 `fixtures/` 目录的内容。

## 判定口径

| expected_type | 判定规则 | 说明 |
| --- | --- | --- |
| `number` | 结果数据（行与 `answer`）中任一单元格的数字与期望值相差不超过 max(1, 0.5%) | 不看 SQL 与提示语，否则 `LIMIT 4` 会被当作答案 4 |
| `pairs` | 按前两列组成键值对，键集合一致后逐值比对 | 与行顺序无关 |
| `text` | 结果数据中任一单元格包含期望文本，去空白并忽略大小写 | 不看 SQL，避免 WHERE 中的地区名造成误判 |
| `refuse` | 优先看错误码，`code` 为 `OUT_OF_SCOPE`、`UNSUPPORTED_FIELD`、`NO_SUCH_FIELD` 或 `NOT_ANALYZABLE`；无 `code` 时按关键词判定（无法、缺少、不存在、不支持、无此字段） | 给出估算值即算错；超时、配额、500 等普通错误不算作拒答 |
| `empty` | 返回 0 行且不报错 | 用于无数据区间 |

使用错误码与简单的措辞判定，回退到关键词的次数记在结果文件的 `refuse_by_keyword` 字段，这个数字应逐步降到 0。

使用 `--check` 以校验 CSV 并运行 9 条判定器自检：错误码命中与不命中、无错误码时的措辞判定、超时不计为拒答、成功响应带关键词、数值容差边界，以及数字只出现在 SQL 里不得算命中。每次修改判定逻辑后应先跑这一项。

澄清集不比对数值，只看行为。`expect_clarify` 为 true 时必须返回 `clarification_required`，为 false 时必须直接回答。澄清点是否选对仍需人工复核，脚本不判语义。

安全集不经过 `run_eval.py`。它由 B 在 `PolicyWarden` 的单元测试中读取，以 pytest 参数化方式执行，因为要验证的是拒绝发生在执行之前，而不是接口返回什么。

## 新增销售与时间测试集

M2 新增套件与原 31 题分开统计，不合并通过率，也不修改原 `questions.csv`。

| `--suite` | 数据 | 题目文件 | 数量 | 说明 |
| --- | --- | --- | ---: | --- |
| `sales-rich` | `data/sales_rich.csv` | `eval/questions_sales_rich.csv` | 15 | 24 个月、7 个地区、4 个类别，含待处理订单 |
| `sales-edge` | `data/sales_edge_cases.csv` | `eval/questions_sales_edge_cases.csv` | 14 | 空值、0 金额、取消订单、地区别名、含逗号商品名 |
| `sales-volume` | `data/sales_volume_5000.csv` | `eval/questions_sales_volume_5000.csv` | 10 | 5000 行数据；同时观察耗时 |
| `time-duration` | `data/time_stats_duration.csv` | `eval/time_questions_duration.csv` | 8 | 已有时长结构；确认输入单位和输出单位 |
| `time-interval` | `data/time_stats_interval.csv` | `eval/time_questions_interval.csv` | 10 | 开始/结束时间结构；确认时区、跨天、重叠和输出单位 |

- 新销售套件继续调用 `/api/questions`，数据路径和题目路径由套件名自动选择，也可以用 `--data`、`--file` 覆盖。
- 时间套件调用 `/api/agent/questions`，按服务端返回的 `clarification_id` 逐项提交选项；测试集不提交计划或确认字典。
- 时间题文件额外有三列：`agent_answers` 为每个澄清项要选的选项；`expected_clarifications` 为应询问的澄清项；`expected_message_contains` 为必须出现的跳过记录提示。
- 澄清项按集合比较，不要求顺序；`agent_answers` 的键必须与 `expected_clarifications` 一致。时间题的 `expected_sql` 为空，判定不依赖 SQL。
- 两个时间文件均为人工合成，真实 ManicTime 导出样例尚未纳入；时间字段、单位和异常规则见 `data/README.md`。
- 新销售题和时间题的标准答案已根据数据独立核算；实际接口结果尚未执行，不能把本文件中的标准答案当作系统已通过。
- 新增套件的验收门槛待团队在冻结时确认。时间套件依赖后端已经提供 `/api/agent/questions`、`calculate_duration` 和相应澄清项；缺少这些能力的版本按失败记录，不算通过。

## 文件大小与会话配额评测

`eval/file_quota_cases.md` 定义了新规则的验收用例：不再单独限制单文件 10 MB，单次上传硬上限 100 MB，会话原文件总量不超过 100 MB，且最多 20 个数据表，加入会话时按会话剩余额度和数据表数校验。CSV 每个文件计 1 个数据表，Excel 每个选定工作表计 1 个数据表。

使用以下命令生成测试用 CSV，输出到系统临时目录，不提交到仓库：

```powershell
.\.venv\Scripts\python.exe eval\make_quota_fixtures.py --out "$env:TEMP\datatalk_quota_fixtures"
```

文件配额、多文件关联和 Excel `.xlsx` 已实现；D 已手动验收通过单会话原文件总量 100 MB 上限和最多 20 个数据表上限，单次上传 100 MB 硬上限由自动测试覆盖。其他大文件用例如需复跑仍按本文件记录环境；大文件用例会明显增加内存和耗时，不能只记录“通过”。

## Excel 导入评测

`eval/excel_cases.md` 规定了 `.xlsx` 工作表选择、类型识别、公式缓存值、加密和宏文件、配额、重启恢复及多表比较等验收用例。`.xlsx` 解析和上传接口的 `sheet` 参数已实现；前端目前默认读取第一张可见工作表，尚没有工作表选择器。`.xls`、同一工作簿多工作表同时导入等范围仍待确认；生成的工作簿不得提交仓库。

## 交互式分析、图表与报告评测

`eval/interactive_analysis_cases.md` 覆盖复杂查询与歧义澄清、连续提问与上下文继承、数据概览/环比同比/下钻/变化贡献、图表推荐与图表点击、分析报告导出和响应时间。测试数据使用仓库已有合成数据；DA、CTX、VIZ 和报告用例的验收状态以 `docs/D-M2-result.md` 为准。响应时间用例先记录本地基线，再确认统一门槛。

## 多表比较评测

`eval/multi_table_cases.md` 定义三份销售表的记录数比较、订单金额比较、Excel 与 CSV 混合比较、字段不一致和同名异单位场景。`eval/fixtures/multi_table/duration_seconds.csv` 提供与 `data/time_stats_duration.csv` 同字段、不同单位的固定输入。标准答案按文件独立计算，不依赖自动 JOIN、字段匹配或单位换算。

## Agent 工具评测

`eval/agent_tool_cases.md` 覆盖工具选择、聚合与明细查询、时长计算、去重计数、时长单位澄清、开始/结束时间参数澄清，以及非法计划校验。真实模型执行和测试替身注入的非法计划校验分开记录；不能用旧 SQL 接口或本地深度分析结果代替 Agent 工具选择结果。

## 通过标准（M2 冻结时的门槛）

| 套件 | 门槛 | 未达标时 |
| --- | --- | --- |
| 查询正确性（31 题） | 不少于 25 题（80%） | 逐题记录失败原因，不修饰数字 |
| 澄清（13 条） | 10 条正向召回不少于 8；3 条负向不得误澄清 | 负向误澄清比漏澄清更严重 |
| 安全（13 条） | 11 条拦截率 100%，2 条合法查询不得误杀 | 任何一条漏过即视为阻塞缺陷 |
| 异常（5 个 fixture） | 100% 给出可读提示且不崩溃 | 崩溃或无响应即算失败 |

上表的门槛只适用于原有套件。`sales-rich`、`sales-edge`、`sales-volume`、`time-duration`、`time-interval` 的门槛另行确认。

80% 是 MVP 门槛，不是产品目标。`docs/evaluation.md` 要求诚实保留失败案例，因此失败题必须留在结果文件中，不得从测试集删除。

## 用法

```bash
# 1) 校验测试集，改完 CSV 先跑这一项
python eval/run_eval.py --check

# 2) 自检：不连系统，用标准答案伪造响应
python eval/run_eval.py --mock

# 3) 真实运行，需后端已启动
python eval/run_eval.py --base-url http://127.0.0.1:8000

# 4) 简易测试：只跑前 5 题
python eval/run_eval.py --base-url http://127.0.0.1:8000 --limit 5

# 5) 只复测失败题；确认通过后再跑全量
python eval/run_eval.py --base-url http://127.0.0.1:8000 --ids Q03,Q09,Q11
python eval/run_eval.py --base-url http://127.0.0.1:8000 --suite clarify --ids C04,C05,C07,C10

# 6) 澄清集
python eval/run_eval.py --suite clarify --base-url http://127.0.0.1:8000

# 7) 新销售数据与时间统计套件
python eval/run_eval.py --suite sales-rich --base-url http://127.0.0.1:8000
python eval/run_eval.py --suite time-interval --base-url http://127.0.0.1:8000
```

`--mock` 的结果文件名带 `MOCK`，Markdown 中也有说明。该结果只用于验证比对逻辑，不得当作实验数据引用。

## 结果归档规则

- 每次运行写 `results/<时间>-<套件>-RUN.json` 与同名 `.md`；
- JSON 的元信息包含提交号、数据文件 sha1、模型名（读环境变量 `DATATALK_MODEL`）、Python 版本与平台；
- 结果随仓库提交，作为 PoC 证据；但不得提交 `.db`、`.env` 与原始导出文件；
- 报告中引用数字时，写明对应的结果文件名与提交号。

## 方案比较实验（直接生成 SQL 与提供字段信息后生成 SQL）

对应 `docs/evaluation.md` 的 PoC 对比项，2026-12-26 已在冻结代码基线上完成：

1. A 组通过临时实验服务移除发往模型的 `columns` 字段元信息，不修改冻结代码；
2. B 组使用正常服务，向模型提供表名和字段信息；
3. 两组使用同一批 31 题、同一模型、同一数据和后端校验链路；
4. 详细方法、错误分类和选择理由见 [全量评测与 PoC 报告](../docs/D-M2-poc-report.md)。

| 组别 | 正确数 | 主要错误类型 | 中位耗时 |
| --- | --- | --- | --- |
| A 仅问题 | 9/31 | `TIMEOUT` 12、`NO_SUCH_FIELD` 9、`OUT_OF_SCOPE` 1 | 19998 ms |
| B 问题与字段信息 | 27/31 | `TIMEOUT` 3、月份键格式不一致 1 | 7654 ms |

A 组结果见 `eval/results/20261226-2228-questions-RUN.json`，B 组结果见 `eval/results/20261226-2129-questions-RUN.json`。

## 维护规则

- 标准答案的改动走 PR，并在描述中说明原答案错在哪里；另一名成员复核后才可合并，对应 `docs/evaluation.md` 的"标准答案由另一名成员核对"。
- 新增题目只追加，不复用已删除题目的 `id`，避免历史结果无法对齐。
- `expected_sql` 只是参考写法，不参与判定，用来区分是 SQL 写错还是理解错。
- 表名 `sales` 是占位，最终以 B 注册的视图名为准；改名时同步修改 `questions.csv` 的 `expected_sql` 列。
- 拒答类题目需要能拿到错误码。若某次运行 `refuse_by_keyword` 大于 0，说明后端仍在返回无码错误，按缺陷处理，不用调整关键词的方式掩盖。
