# C 模块前端实现与联调验证

2026-12-21 · 分支 `feature/c-agent-frontend` · 技术栈：React 19 + TypeScript + Vite 6 + ECharts 5（2026-12-22 起 `new-feature` 增加 Excel 导入、按数据语义选图并移除月度预测入口；后续增加 Agent 明细查询、最大值/最小值/去重计数和可核对计划步骤）

## 本地运行方式

### 方式一：单进程一体化运行（推荐用于演示与验收）

在仓库根目录先构建前端，再直接启动原有 FastAPI 单进程服务；后端会自动在 `/` 托管 `frontend/dist`（不干扰 `/api/*` 与 `/docs`）：

```powershell
cd frontend
npm install
npm test
npm run build
cd ..
.\.venv\Scripts\python.exe -m uvicorn datatalk.app:app --host 127.0.0.1 --port 8000 --workers 1
```

启动后在浏览器打开 `http://127.0.0.1:8000/` 即可使用完整界面，同时 `http://127.0.0.1:8000/docs` 仍可用于接口调试。

### 方式二：前后端分离热更新开发

终端 1 启动后端：

```powershell
.\.venv\Scripts\python.exe -m uvicorn datatalk.app:app --host 127.0.0.1 --port 8000 --workers 1
```

终端 2 启动 Vite 开发服务器（已配置 `/api` 代理到 `127.0.0.1:8000`）：

```powershell
cd frontend
npm run dev
```

浏览器访问 `http://127.0.0.1:5173/`。

### 测试与检查命令

```powershell
cd frontend
npm test          # Vitest 单元与流程测试
npm run typecheck # TypeScript 检查
npm run build     # 类型检查 + 生产构建
cd ..
.\.venv\Scripts\python.exe -m pytest -q tests  # 后端完整回归
```

> 应用默认运行 Agent 工具分析，可在对话页顶栏切换到“经典 SQL 问答”。两种模式共用上传、字段概览、结果卡、图表、SQL 抽屉和错误态。上传页右上角的问号可展开快速开始指南；左侧工作区支持折叠；历史上传的数据从历史会话接口读取。对话页可切换当前分析的数据表，并使用“比较全部数据表”发起多表比较。

## Agent 模式接入

- 默认使用 `POST /api/agent/questions`：首次提交 `file_id`、`session_id` 和 `question`；需要澄清时服务端返回 `clarification_id`，后续提交同一 `session_id` 的 `clarification_id` 和 `choice`。
- 计划、累计选择和原始问题都保存在服务端；前端只持有 `session_id` 和一次性 `clarification_id`，不提交 `plan`、`pending_plan` 或 `confirmed`。
- 支持连续澄清：
  - 起止时间计算：`timezone` → `cross_day` → `overlap` → `unit`（输出单位）；
  - 已有时长列求和/均值：`input_unit`（原始单位）→ `output_unit`（输出单位）。
- 结果卡展示本次数据来源、工具步骤、用户确认口径、结果单位、筛选条件、可展开的只读 SQL 抽屉；非空结果中的跳过记录提示会以警告条展示。
- 旧 `POST /api/questions` 保留在“经典 SQL 问答”模式，原有 `metric`/`order_status` 连续澄清、示例问题和边界演示仍可使用。
- 结果表格、ECharts 图表（柱状图/折线图/数据表切换）、KPI、CSV 导出、列排序和 SQL 高亮均保留；Agent 结果的 `value` 输出支持按一个或多个分组维度生成图表标签。

## 功能与接口对齐

| 模块 | 实现内容 | 对应约定 |
| --- | --- | --- |
| 上传数据 (`UploadView`) | 拖拽/点击选择 CSV / Excel (.xlsx) 文件，使用 `FormData` 提交 `POST /api/files`；Excel 默认读取第一张可见工作表，上传接口支持 `sheet` 参数；展示行数、列数、格式、当前工作表、`warnings` 与字段预览；失败保留上一份文件；右上角问号展开快速开始指南；下方展示历史上传的数据 | `docs/api-draft.md` 上传约定 |
| 数据概览 (`OverviewView`) | 按 CSV 原始列顺序展示字段名、类型标签（文本/数值/日期）与支持的分析操作；展示最小出站说明 | `docs/scope.md`、`docs/api-draft.md` |
| 对话分析 (`ChatView`) | Agent/经典模式切换；按当前文件类型推荐问题（含明细记录示例）；消息时间线、模式化加载态、45 秒客户端超时保护；说明支持明细、筛选、排序、数量限制、汇总、极值、去重计数和时间差分析 | `docs/plan.md` M1/M2、Agent 接口 |
| Agent 澄清 (`ClarificationCard`) | 展示连续澄清问题与选项，提交选项键 `choice`；为原始单位/输出单位/时区/跨天/重叠/输出单位提供规则提示；展示已确认分析口径和失效状态 | `docs/api-draft.md` Agent 提问 |
| 结果卡与图表 (`ResultCard`, `ChartPanel`) | 展示来源、分析步骤、确认口径、结果单位、筛选条件；分析步骤包含所选字段、聚合操作/字段/分组、排序方向与数量限制；单值 KPI；按数据语义推荐柱状图、横向柱状图、折线图或差值图，并按后端 `chart` 语义和可用视图动态切换；多分组维度图表；较长分类自动使用横向条形图；图表范围说明；列排序、CSV 导出、空结果和跳过记录提示 | `docs/agent-executor.md`、`docs/api-draft.md` |
| SQL 抽屉 (`SqlDrawer`) | 侧滑审计抽屉，含深色 SQL 高亮、行号、一键复制、只读校验标识、数据来源、已确认口径与筛选条件提取；支持 Agent 生成的 CTE/窗口 SQL | `docs/plan.md`、`docs/agent-executor.md` |
| 错误态 (`ErrorCard`) | 按 `code` 区分业务拒答、会话/文件失效、超时、安全拦截、资源超限、依赖不可用和 `NOT_SUPPORTED`；错误不展示为成功，提供重试、重传、字段参考与示例问题动作 | `docs/api-draft.md` 错误码表 |
| API client (`api/client.ts`) | `postAgentQuestion` 与 `postQuestion` 共用请求/超时/非 2xx 解析；校验成功与澄清响应结构，未知状态或缺失关键字段按错误处理 | `docs/api-draft.md` |

## 验证记录

### 自动化测试

- 前端单元与流程测试：`npm test` — **10 个测试文件（9 个运行、1 个真实后端联调跳过）/ 41 项通过、1 项跳过**。覆盖 API 非 2xx/业务错误/超时与网络异常映射、Agent 会话与连续澄清请求、样例销售和时间数据的客户端流程、单位与口径标签、计划步骤与筛选条件、明细选择与去重计数计划标签、图表语义与后端差值图提示、结果卡动态标签页、SQL 高亮及全部错误码。
- 类型检查与生产构建：`npm run typecheck`、`npm run build` — **通过**。构建产生大 chunk 提示，不影响产物生成。
- 后端完整回归：`.\.venv\Scripts\python.exe -m pytest -q tests` — **358 项通过，12 个子测试通过**（含 Excel 上传、工作表持久化会话恢复、明细查询、max/min/distinct_count、重复日期与人数口径保护等测试）。

### 真实后端联调验证

使用真实 FastAPI + DuckDB（模型计划/经典 SQL 用临时模拟响应注入，不访问真实云端模型）和前端 `api/client.ts` 函数完成：

1. 上传 `sample_sales.csv`，调用旧 `/api/questions` 返回 `[["食品", 650], ["家居", 532], ["文具", 250]]`；
2. 上传 `sample_time.csv`，调用 `/api/agent/questions`，依次完成 `timezone` → `cross_day` → `overlap` → `unit` 四次澄清，最终返回浏览器 210 分钟、编辑器 120 分钟、零时长 0 分钟及跳过记录提示。

> 上述为临时联调用例，未作为常驻测试提交；常驻前端流程测试使用相同样例数据和响应结构，在 `frontend/src/flows/clientFlow.test.ts` 中模拟网络层。

### 浏览器端到端验收建议

1. 上传 `data/sample_sales.csv`，在 Agent 模式提问“已完成订单的订单金额合计是多少？”，确认结果显示来源、分析步骤、SQL 抽屉和图表切换。
2. 切换到“经典 SQL 问答”，提问“哪个商品销量最高？”，确认原有 `metric` → `order_status` 连续澄清仍可使用。
3. 载入 `sample_time.csv`，在 Agent 模式提问“各应用的使用时长是多少？”，依次确认时区、跨天、重叠和输出单位；确认结果卡显示“时区/跨天规则/重叠规则/输出单位”、结果单位和跳过记录提示。
4. 用已有时长列文件验证“原始单位”和“输出单位”分别展示；确认结果单位与两者区分。
5. 替换文件后使用旧澄清标识、断开后端或触发超时，确认错误卡显示对应错误且不展示结果行。
