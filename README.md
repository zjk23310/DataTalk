# DataTalk

面向个人或小团队的中文对话式数据分析原型：上传表格数据，通过自然语言提问和多表比较，获取可核对的表格、图表和 SQL。

## 项目状态

上传后点击「查看完整数据概览」，可直接查看中文字段释义、数据范围、缺失与重复情况，无需先创建会话或配置模型。对话页按当前表推荐问题，切换数据表后示例同步更新。英文列名的中文释义仅供参考，查询沿用原列名。见[概览与推荐问题](docs/B-analysis.md#1-数据概览-overview)。


会话内已提供[数据概览、环比与同比、下钻和变化贡献接口](docs/B-analysis.md)。上传 CSV 或 Excel 并创建会话后，可通过 `/docs` 使用这四个接口，无需模型密钥。也可以直接通过会话提问，依次输入“按月统计已完成订单销售额”“2月比1月增长了多少？”“哪些商品类别贡献最大？”“只看食品，按地区下钻”“返回上一级”。这些问题使用本地规则和 B 的受控计算，支持切表、澄清和历史恢复。前端已接入图表点击下钻（维度选择、面包屑、返回上一级/重置到顶层）与深度分析面板（环比/同比、变化贡献），并完成手机网页响应式适配。

项目处于原型阶段：已实现 CSV / Excel (.xlsx) 上传（默认第一张可见工作表，网页上传 `.xlsx` 时可指定工作表名称，也可通过上传接口的 `sheet` 查询参数选择工作表）、字段识别、有限范围的口径澄清、SQL 生成、受控 DuckDB 查询、Agent 工具分析、网页端历史会话、会话级上下文记忆与连续追问，以及单会话多文件关联与持久化管理（单次上传硬上限 100 MB，单会话原文件总量不超过 100 MB，最多 20 个数据表）。已支持多表记录数或同名数值列合计比较、指定格式的应用时长比较，以及按数据语义推荐柱状图、横向柱状图、折线图或差值图。当前版本已移除独立月度预测页面、公开预测接口和 Agent 月度预测流程；预测与回测计算核心保留为内部模块，供后续深度解析图表入口复用。手机网页响应式适配（≤768px 底部标签栏导航，360×640 / 390×844 视口验证）已完成，手机版网页已由其他成员完成评测。`http://101.37.31.227:8080` 是临时手机验收服务器：电脑运行后端时供手机浏览器打开已验收页面条目，使用合成数据，不是生产部署；HTTPS、访问控制、多用户隔离、文件生命周期和备份列为后续生产化事项，不纳入当前手机页面验收。

项目已于 2026-12-26 在 `main` 的 `d4217a5` 完成 M2 代码冻结；2026-12-27 在 `c2ddf64` 上重跑真实模型评测。最近一次真实模型评测结果为 31 题 26/31（83.9%）、澄清 13/13、安全 13 条通过；后端全量测试 537 项、前端 92 项通过（2 项跳过），前端类型检查和生产构建通过。全量执行还覆盖 sales-rich 13/15、sales-edge 11/14、sales-volume 9/10、time-duration 8/8、time-interval 6/10。31 题本轮失败为 Q03、Q06、Q08、Q23 超时和 Q16 月份键格式不一致；扩展套件另有 SR05、SE04 误澄清、SE11 `POLICY_DENIED`、SE14 数值未匹配及 SV07、TI02、TI03、TI05、TI07 超时。M2 归档的方案比较中无字段信息的 A 组为 9/31，提供字段信息的 B 组为 27/31；本次未重跑方案比较。详见 [M3 测试结果](docs/D-M3-result.md)、[M2 冻结记录](docs/D-M2-freeze.md)、[项目整体报告](docs/项目整体报告.docx)、[M2 测试结果](docs/D-M2-result.md)、[全量评测与 PoC 报告](docs/D-M2-poc-report.md) 和 [M2 集成验收记录](docs/D-M2-integration-acceptance.md)。

项目文档：[摘要](docs/摘要.md)、[细化设计](docs/细化设计.md)、[变更日志](docs/变更日志.md)、[Agentic 开发反思](docs/Agentic开发反思.md)、[开放问题与风险](docs/开放问题与风险.md)、[AI 工具反思](docs/AI工具反思.md)、[答辩提纲](docs/答辩提纲.md)。


## 原型目标

首期覆盖销售订单表和经确认的一种时间统计表（例如 ManicTime 导出），支持 CSV 和 Excel 工作簿导入。完成“上传或恢复会话 → 提问 → 必要时澄清 → 受控查询或工具执行 → 结果、多表比较和图表 → 展示与保存”的主流程。支持明细查看、汇总、筛选、分组、排序、简单时间趋势、多表比较和基于数据语义的图表。独立月度预测入口已移除；当前结果保留数据来源、口径、筛选条件及可查看的 SQL。

临时手机验收服务器已提供可用访问地址，并在运行数据目录中持久保存会话和文件；它不是生产或多人服务，验收结束后应停止服务并清理上传内容。HTTPS、访问控制、多用户隔离、文件生命周期和备份列为后续生产化事项。若使用云端模型，默认仅发送问题、字段名、类型等必要元信息，不发送原始数据行、查询结果或预测值。字段名和问题仍可能含有敏感信息，演示应使用脱敏数据。

## 仓库目录

```text
DataTalk/
├── README.md
├── .gitignore
├── CONTRIBUTING.md
├── datatalk/                      # 中文问题转 SQL 模块
├── frontend/                      # 电脑网页前端，React + TypeScript + Vite + ECharts
├── tests/                         # 模型接口和样例数据测试
├── data/
│   ├── sample_sales.csv          # 人工构造的模拟数据
│   ├── sales_rich.csv            # 24 个月常规销售数据
│   ├── sales_edge_cases.csv      # 边界情况数据
│   ├── sales_volume_5000.csv     # 5000 行数据
│   ├── time_stats_duration.csv   # 合成的已有时长数据
│   ├── time_stats_interval.csv   # 合成的开始/结束时间数据
│   └── README.md                 # 数据说明和参考值
└── docs/
    ├── scope.md                   # 实现边界与技术路径
    ├── team.md                    # 团队分工
    ├── api-draft.md               # 联调接口草案
    ├── history-sessions.md        # 历史会话与 SQLite/原始文件持久化
    ├── A-conversation-context.md  # 会话级上下文记忆与连续追问
    ├── evaluation.md              # 测试与实验计划
    ├── plan.md                    # 里程碑和任务计划
    ├── 需求变更汇总与实施建议.md
    ├── 关键设计决策与实现变更对照.md
    └── ...                        # 各模块验证记录
```

## 开始协作

1. 阅读 [实现边界](docs/scope.md) 和 [团队分工](docs/team.md)。
2. 以 [接口草案](docs/api-draft.md) 为起点共同确认字段与错误格式。
3. 使用 [模拟数据](data/sample_sales.csv) 开发首条完整流程。
4. 按 [实验计划](docs/evaluation.md) 记录真实结果、失败原因和改进。
5. 阅读 [需求变更汇总与实施建议](docs/需求变更汇总与实施建议.md)，确认 M2 首期范围。

## 本地启动项目（Windows PowerShell）

以下命令从项目根目录执行。需要 Python 3.10 或以上、Node.js 和 npm；常规 Agent 和经典 SQL 问答需要可用的 OpenAI 兼容模型服务。会话中的数据概览、月度对比、下钻和贡献分析支持本地识别的中文表达，详见 [分析问答示例](docs/A-conversation-context.md#8-会话中的深度分析)。

### 1. 安装后端依赖

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

如果已有可用的 `.venv`，可以跳过创建虚拟环境，直接安装依赖。

### 2. 配置模型

首次使用时，将示例文件复制为 `.env`，再用编辑器填写模型地址、模型名称和 API Key：

```powershell
Copy-Item .env.example .env
notepad .env
```

如果项目根目录已有 `.env`，直接检查或编辑现有文件即可，不要覆盖原有配置。`.env` 不应提交到 Git。未配置模型时仍可启动服务，但需要调用模型的提问功能无法正常使用。

### 3. 安装并构建前端

```powershell
cd frontend
npm install
npm run build
cd ..
```

构建成功后，FastAPI 会从 `frontend/dist` 提供网页。修改前端源码后，需重新构建才能在该地址看到更新。

### 4. 启动并访问

```powershell
.\.venv\Scripts\python.exe -m uvicorn datatalk.app:app --host 127.0.0.1 --port 8000 --workers 1
```

浏览器打开 <http://127.0.0.1:8000/> 使用网页，或打开 <http://127.0.0.1:8000/docs> 查看接口文档。在运行服务的终端按 `Ctrl+C` 停止。当前状态管理依赖单进程，请保持 `--workers 1`。

如需前端热更新，可在保持后端运行的同时打开另一个 PowerShell 窗口，在项目的 `frontend` 目录执行 `npm exec -- vite`，然后访问 <http://127.0.0.1:5173/>；Vite 会将 `/api` 请求代理到本地后端。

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

命令行使用固定样例结构；HTTP 接口使用上传文件解析得到的结构，表名为 `sales`。模型请求只发送问题、表名、字段名及类型和已确认口径，**不发送原始数据行**。问题和字段名本身也可能含敏感信息。

HTTP 联调方式：安装 `requirements.txt` 后运行 `.venv\Scripts\python.exe -m uvicorn datatalk.app:app --host 127.0.0.1 --port 8000 --workers 1`，通过 `/docs` 上传文件，再调用 `/api/questions`。Agent 计划、连续澄清和执行流程通过 `POST /api/agent/questions` 提供，旧的 `/api/questions` 保持不变。具体请求、澄清选项和错误见 [接口草案](docs/api-draft.md)。旧的 `/api/questions` 与 `/api/agent/questions` 仍使用单进程内存状态，服务重启后需重新上传；历史会话接口 `/api/sessions` 会把原始数据文件和会话持久化，重启后可继续，见 [历史会话](docs/history-sessions.md)。生成的 SQL 经有限口径检查及 B 的安全检查后才会执行，仍须评估结果正确性；SQL 执行失败后的单次自动修复已从后续需求中移除。真实模型复测见 [澄清口径复测](docs/clarification-retest.md)。

## 历史会话（多文件，后端管理）

> 单会话最多关联 20 个数据表，原文件总量不超过 100 MB；单次上传硬上限 100 MB。支持 `.csv` 与 `.xlsx`；Excel 默认读取第一张可见工作表，上传接口可用 `sheet` 参数指定工作表，公式只读取缓存值，不执行宏或外部链接。

每个会话可关联多份 CSV / Excel 数据表，并在同一会话中选择数据表分析或进行比较：

- `POST /api/sessions` 从已上传的 `file_id` 创建会话；`GET /api/sessions` 查看列表；`GET /api/sessions/{session_id}` 打开并回看问题、确认口径、结果和 SQL。响应保留 `file` 主文件兼容字段，并返回 `files`（1 至 20 份）、`files_available`、`files_message`、`file_count`、`total_size_bytes`、`max_files` 和 `max_bytes`。
- `POST /api/sessions/{session_id}/files` 关联更多 CSV / Excel 文件。超过 100 MB 返回 413 `RESOURCE_EXCEEDED`，超过 20 个数据表返回 409 `INVALID_ARGUMENT`；已关联但不存在的文件不会被覆盖。`DELETE /api/sessions/{session_id}/files/{file_id}` 移除除主文件外的数据表，并释放会话配额。
- `POST /api/sessions/{session_id}/questions` 支持通过 `file_id` 指定当前分析的数据表，通过 `file_ids` 指定比较的数据表集合；也可在问题中写文件名、第几份文件，或使用“比较所有数据表”等表达。未指定时，新的单表问题默认分析第一份主文件；连续追问继承当前有效上下文，可修改/删除/重置条件或引用更早的分析和查询结果值。跨表 JOIN 或自动合并仍不支持。详见 [A 模块上下文](docs/A-conversation-context.md)。
- 多表比较可确认记录数或所有数据表共有的同名数值列合计，然后分别读取各文件计算；结果按“第N份：文件名”列出。多份数据表均含 `Name` 和 `Duration` 且时长为 `时:分:秒` 时，也可比较各应用使用时长，结果展示各文件累计值与相对第一份的差值；不合并重叠记录，也不能推断变化原因，此路径不生成 SQL。
- 原始 CSV / Excel 文件默认保存在 `uploads/files/<file_id>.csv` 或 `<file_id>.xlsx`，SQLite 默认保存在 `uploads/history.sqlite3`；可用环境变量 `DATATALK_DATA_DIR` 修改目录。两个位置都已忽略提交。
- 服务重启后，历史列表、详情、当前有效上下文、多文件关联和配额状态都可恢复；继续提问会从磁盘重新载入所选文件。任一文件缺失时详情仍可打开并用 `files_message` 提示；内容变化通过 SHA-256 发现。待确认澄清状态也会保存（包括待分析的目标文件和该轮上下文），重启后可在 15 分钟内继续。
- 请求和响应示例、存储结构、旧数据库迁移、测试范围和限制见 [历史会话](docs/history-sessions.md) 和 [接口草案](docs/api-draft.md)。

电脑端运行与测试：在 `frontend` 目录执行 `npm install`、`npm test`、`npm run build`，再启动上面的 FastAPI 服务并打开 `http://127.0.0.1:8000/`。对话页默认使用 Agent 工具分析，可切换到经典 SQL 问答。详见 [前端实现与联调说明](docs/C-frontend.md)。

电脑网页前端先构建 `frontend/dist`，再由同一 FastAPI 进程在根路径 `/` 托管；开发模式、页面说明和测试记录见 [前端实现与联调验证](docs/C-frontend.md)。

离线验证（使用本地模拟模型响应，不验证真实模型效果）：

```powershell
.venv\Scripts\python.exe -m pytest -q tests
```

测试使用临时 `DATATALK_DATA_DIR`，覆盖历史会话重启恢复、连续澄清恢复、会话级上下文继承/修改/重置、历史与结果值引用、长会话、会话隔离、多文件关联/移除与重启恢复、任一文件缺失/内容变化、旧数据库迁移、多表比较确认和分别计算且不调用模型、指定数据表分析与主文件内部比较等场景，不会在仓库中生成 SQLite 数据库或上传文件。D 已另行手动验收通过单会话原文件总量 100 MB 上限和最多 20 个数据表上限。

技术方向暂定为 FastAPI、DuckDB 和 ECharts；对话流程可使用 LangGraph 或简单 Python 状态流程，最终选择以 PoC 和团队决策为准。

## 作业交付提醒

提交实际代码和运行说明、改进后的设计、PoC 评估、生产化进展、开放问题、AI 工具与开发反思及团队贡献。课堂展示前准备 slides 和演示视频；以课程 Canvas 最新要求为准。
