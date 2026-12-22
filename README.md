# DataTalk

面向个人或小团队的中文对话式数据分析原型：上传表格数据，通过自然语言提问、预测或多表比较，获取可核对的表格、图表和 SQL。

## 项目状态

项目处于原型阶段：已实现 CSV 上传、字段识别、有限范围的口径澄清、SQL 生成、受控 DuckDB 查询、Agent 工具分析、网页端历史会话，以及每个会话最多两份 CSV 的后端关联与持久化管理。已支持两表基础比较、[电脑网页月度预测](docs/forecast-frontend.md)及[临时 Agent 预测接口](docs/agent-forecast.md)；预测尚未接入网页对话和历史保存，手机网页适配和部署尚未完成。单会话多文件（单次上传硬上限 100 MB，会话原文件总量 100 MB，最多 20 个数据表）、Excel 导入和多表比较已列入 M2，尚未实现。

## 原型目标

首期覆盖销售订单表和经确认的一种时间统计表（例如 ManicTime 导出），支持 CSV 和 Excel 工作簿导入。完成“上传或恢复会话 → 提问 → 必要时澄清 → 受控查询或工具执行 → 结果、预测或多表比较 → 展示与保存”的主流程。支持汇总、筛选、分组、排序、简单时间趋势、单指标按月预测和多表比较；结果包含数据来源、口径、筛选条件及可查看的 SQL。

当前在本机处理文件和查询，后续将部署到服务器并持久保存会话。若使用云端模型，默认仅发送问题、字段名、类型等必要元信息，不发送原始数据行、查询结果或预测值。字段名和问题仍可能含有敏感信息，演示应使用脱敏数据。

## 仓库目录

```text
DataTalk/
├── README.md
├── .gitignore
├── CONTRIBUTING.md
├── datatalk/                  # 中文问题转 SQL 模块
├── frontend/                  # 电脑网页前端，React + TypeScript + Vite + ECharts
├── tests/                     # 模型接口和样例数据测试
├── data/
│   ├── sample_sales.csv       # 人工构造的模拟数据
│   ├── sales_rich.csv         # 24 个月常规销售数据
│   ├── sales_edge_cases.csv   # 边界情况数据
│   ├── sales_volume_5000.csv  # 5000 行数据
│   ├── time_stats_duration.csv   # 合成的已有时长数据
│   ├── time_stats_interval.csv   # 合成的开始/结束时间数据
│   └── README.md              # 数据说明和参考值
└── docs/
    ├── scope.md               # 实现边界与技术路径
    ├── team.md                # 团队分工
    ├── api-draft.md           # 联调接口草案
    ├── history-sessions.md    # 历史会话与 SQLite/CSV 持久化
    ├── evaluation.md          # 测试与实验计划
    ├── plan.md                # 里程碑和任务计划
    ├── 需求变更汇总与实施建议.md
    └── ...                    # 各模块验证记录
```

## 开始协作

1. 阅读 [实现边界](docs/scope.md) 和 [团队分工](docs/team.md)。
2. 以 [接口草案](docs/api-draft.md) 为起点共同确认字段与错误格式。
3. 使用 [模拟数据](data/sample_sales.csv) 开发首条完整流程。
4. 按 [实验计划](docs/evaluation.md) 记录真实结果、失败原因和改进。
5. 阅读 [需求变更汇总与实施建议](docs/需求变更汇总与实施建议.md)，确认 M2 首期范围。

## 运行 SQL 生成原型

需要 Python 3.10 或以上，以及提供 OpenAI 兼容 chat completions 接口的模型服务。在项目根目录创建 `.env`（可从 `.env.example` 复制），以 DeepSeek 为例，填写：

```dotenv
DATATALK_LLM_ENDPOINT=https://api.deepseek.com/chat/completions
DATATALK_LLM_MODEL=deepseek-v4-pro
DATATALK_LLM_API_KEY=在此填写你的密钥
```

保存后在项目根目录运行：

```powershell
python -m datatalk '各商品类别的销售总额是多少？'
```

如果问题未说明销售额的订单状态，程序会询问“仅已完成订单”还是“全部订单”，输入选项编号并回车后才调用模型。对于含糊的“销量”，还会询问按销售数量还是销售金额。例如：

```powershell
python -m datatalk '哪个商品销量最高？'
```

当前澄清使用针对样例销售表字段的规则，只覆盖常见的销量指标和销售额/销量订单状态口径，不能保证识别所有歧义。已确认口径随原问题、消除销量歧义后的问题及字段信息发给模型；生成 SQL 后进行有限口径校验，不匹配时自动重试生成一次。两次都不能确认时停止，不执行 SQL；复杂但正确的查询也可能被拒绝。

程序自动读取项目根目录的 `.env`。支持空行、`#` 开头的注释及简单的 `KEY=value`（值可用一对单引号或双引号包住）；不支持变量展开和行尾注释。`.env` 中的值优先于同名环境变量；未在文件中定义的配置才从环境变量读取。完整请求地址由所选服务商提供；非本机地址要求 HTTPS。`.env` 已加入 Git 忽略规则，请勿提交真实密钥。

命令行使用固定样例结构；HTTP 接口使用上传文件解析得到的结构，表名为 `sales`。模型请求只发送问题、表名、字段名及类型和已确认口径，**不发送 CSV 数据行**。问题和字段名本身也可能含敏感信息。

HTTP 联调方式：安装 `requirements.txt` 后运行 `.venv\Scripts\python.exe -m uvicorn datatalk.app:app --host 127.0.0.1 --port 8000 --workers 1`，通过 `/docs` 上传文件，再调用 `/api/questions`。Agent 计划、连续澄清和执行流程通过 `POST /api/agent/questions` 提供，旧的 `/api/questions` 保持不变。具体请求、澄清选项和错误见 [接口草案](docs/api-draft.md)。旧的 `/api/questions` 与 `/api/agent/questions` 仍使用单进程内存状态，服务重启后需重新上传；历史会话接口 `/api/sessions` 会把原始 CSV 和会话持久化，重启后可继续，见 [历史会话](docs/history-sessions.md)。生成的 SQL 经有限口径检查及 B 的安全检查后才会执行，仍须评估结果正确性；SQL 执行失败后的自动修复属于后续工作。真实模型复测见 [澄清口径复测](docs/clarification-retest.md)。

## 历史会话（当前最多两份 CSV，后端管理）

> 当前实现仍为每个会话最多两份 CSV；多文件会话（单会话原文件总量 100 MB 或最多 20 个数据表）、会话配额和 Excel 导入为 M2 拟变更，尚未实现。

每个会话最多关联两份 CSV，网页可添加第二份文件并请求有限的双表比较：

- `POST /api/sessions` 从已上传的 `file_id` 创建会话；`GET /api/sessions` 查看列表；`GET /api/sessions/{session_id}` 打开并回看问题、确认口径、结果和 SQL。响应保留 `file` 主文件兼容字段，并新增 `files`（1 至 2 份）、`files_available`、`files_message`。
- `POST /api/sessions/{session_id}/files` 关联第二份 CSV；`DELETE /api/sessions/{session_id}/files/{file_id}` 移除第二份 CSV。第一份主文件不能单独移除；第二份缺失时可移除后回到单文件分析。
- `POST /api/sessions/{session_id}/questions` 支持明确的双表比较：确认记录数或同名数值列合计后分别计算两份文件；普通单表问题仍使用主文件。跨表关联和仅针对第二份文件的提问暂不支持。
- 原始 CSV 默认保存在 `uploads/files/<file_id>.csv`，SQLite 默认保存在 `uploads/history.sqlite3`；可用环境变量 `DATATALK_DATA_DIR` 修改目录。两个位置都已忽略提交。
- 服务重启后，历史列表、详情和两份文件关联都可恢复；继续提问会从磁盘重新载入主文件。任一文件缺失时详情仍可打开并用 `files_message` 提示；内容变化通过 SHA-256 发现。待确认澄清状态也会保存，重启后可在 15 分钟内继续。
- 请求和响应示例、存储结构、旧数据库迁移、测试范围和后续多表比较接入建议见 [历史会话](docs/history-sessions.md) 和 [接口草案](docs/api-draft.md)。网页可添加第二份文件，移除第二份文件暂需调用接口。

电脑端运行与测试：在 `frontend` 目录执行 `npm install`、`npm test`、`npm run build`，再启动上面的 FastAPI 服务并打开 `http://127.0.0.1:8000/`。对话页默认使用 Agent 工具分析，可切换到经典 SQL 问答；演示模式可载入销售样例和时间样例。详见 [前端实现与联调说明](docs/C-frontend.md)。

电脑网页前端先构建 `frontend/dist`，再由同一 FastAPI 进程在根路径 `/` 托管；开发模式、页面说明和测试记录见 [前端实现与联调验证](docs/C-frontend.md)。

离线验证（使用本地模拟模型响应，不验证真实模型效果）：

```powershell
.venv\Scripts\python.exe -m pytest -q tests
```

测试使用临时 `DATATALK_DATA_DIR`，覆盖历史会话重启恢复、连续澄清恢复、两份 CSV 关联/移除与重启恢复、任一文件缺失/内容变化、旧单文件数据库迁移、双表比较确认和分别计算且不调用模型、普通单表提问与主文件内部比较仍成功等场景，不会在仓库中生成 SQLite 数据库或上传文件。

技术方向暂定为 FastAPI、DuckDB 和 ECharts；对话流程可使用 LangGraph 或简单 Python 状态流程，最终选择以 PoC 和团队决策为准。

## 作业交付提醒

提交实际代码和运行说明、改进后的设计、PoC 评估、生产化进展、开放问题、AI 工具与开发反思及团队贡献。课堂展示前准备 slides 和演示视频；以课程 Canvas 最新要求为准。
