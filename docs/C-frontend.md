# C 模块前端实现与联调验证

2026-12-20 · 分支 `feature/c-frontend` · 技术栈：React 19 + TypeScript + Vite 6 + ECharts 5

## 本地运行方式

### 方式一：单进程一体化运行（推荐用于演示与验收）

在仓库根目录先构建前端，再直接启动原有 FastAPI 单进程服务；后端会自动在 `/` 托管 `frontend/dist`（不干扰 `/api/*` 与 `/docs`）：

```powershell
cd frontend
npm install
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

> 提示：应用默认运行完整发行版逻辑，所有上传与提问均直连本地 FastAPI + DuckDB + LLM。点击顶栏「演示模式」按钮可切换显示演示辅助入口（一键向真实后端载入 `sample_sales.csv` 测试数据集、对话页异常态与边界演示快捷提问），不会清空当前已载入的数据或对话记录。

## 功能与接口对齐

| 模块 | 实现内容 | 对应约定 |
| --- | --- | --- |
| 上传数据 (`UploadView`) | 拖拽/点击选择单文件 CSV，使用浏览器 `FormData` 提交 `POST /api/files`；展示行数、列数、`warnings` 提示与字段预览；非 2xx 错误读取 JSON 展示并保留上一份有效文件；新文件成功后立即清空旧对话与待确认澄清 | `docs/api-draft.md` 上传约定 |
| 数据概览 (`OverviewView`) | 按 CSV 原始列顺序展示字段名、类型标签（文本/数值/日期）与支持的分析操作；展示本地优先及最小出站说明 | `docs/scope.md`、`docs/api-draft.md` |
| 对话分析 (`ChatView`) | 推荐示例问题、消息时间线、实时计时加载态（超过 10 秒提示慢响应、客户端 45 秒超时保护） | `docs/plan.md` M1/M2 |
| 澄清卡片 (`ClarificationCard`) | 展示待确认问题与候选选项，提交选项键（`choice`）而非显示文字；支持连续多轮澄清（如 `metric` -> `order_status`），展示已确认口径标签及 15 分钟有效期提示 | `docs/api-draft.md`、`docs/team-handoff-a.md` |
| 结果卡与图表 (`ResultCard`, `ChartPanel`) | 单值 KPI 突出展示；基于列结构自动推荐 ECharts 柱状图或折线图并支持与数据表自由切换；保留高精度数值字符串原样显示不静默截断；支持列排序、结果导出 CSV、空结果常态展示及右侧「计算与可信度」依据面板 | `docs/scope.md`、`docs/B-query.md` |
| SQL 抽屉 (`SqlDrawer`) | 侧滑审计抽屉，含深色 SQL 语法高亮、行号、一键复制、只读校验标识、数据来源、已确认口径与 `WHERE` 筛选条件提取 | `docs/plan.md` |
| 错误态 (`ErrorCard`) | 严格按 `code` 分支处理 `api-draft.md` 全部 10 个错误码，区分拒答类与系统/安全错误，不将错误展示为成功，提供重试、重传、字段参考与示例问题动作 | `docs/api-draft.md` 错误码表 |

## 后端最小配套改动

- `datatalk/app.py`：仅新增本地 Vite 开发源的 `CORSMiddleware` 与条件式静态页面入口（仅当 `frontend/dist/index.html` 存在时托管前端），未修改 `/api/files`、`/api/questions` 及任何数据/安全逻辑。
- `tests/test_frontend_integration.py`：补充根路径与 CORS 预检回归测试。

## 验证记录

### 自动化测试

- 前端单元测试（Vitest）：`npm run test` — **3 个测试文件 / 14 项测试全部通过**（覆盖图表推断、时间格式归一、高精度字符串保留、SQL 筛选提取与词法高亮、全部 10 个错误码分支、API 非 2xx JSON 解析与网络异常映射）。
- 类型检查与生产构建：`npm run build` (`tsc -b && vite build`) — **通过**，生成 `frontend/dist`。
- 后端全套回归：`.\.venv\Scripts\python.exe -m pytest -q tests` — **92 项通过，12 个子测试通过**。

### 浏览器端到端验收（`http://127.0.0.1:8000/`）

1. **真实后端联调验收**：
   - 上传 `data/sample_sales.csv` 返回 HTTP 200，正确显示 12 行、8 列及字段芯片；
   - 上传 `eval/fixtures/empty.csv` 返回 HTTP 400 (`INVALID_ARGUMENT`)，页面弹出告警且保留原 `sample_sales.csv` 可用；
   - 数据概览按顺序展示 8 列类型（5 文本、1 日期、2 数值）；
   - 提问「哪个商品销量最高？」触发真实后端两轮澄清（`metric` -> `amount` -> `order_status` -> `completed`），提交选项键后正常推进流程；
   - 在配置 `.env` 后通过真实 DeepSeek API 与 DuckDB 验证汇总、分组、月度趋势与 ECharts 柱状图/折线图/数据表/SQL 抽屉联动；
   - 切换顶栏「演示模式」开关时，动态控制上传页与对话分析页中的「一键载入测试数据集」和「异常态与边界演示」快捷入口显示，且始终调用真实后端接口。
2. **人工复查发现与修复**：
   - 浏览器窄屏截图复查发现对话顶栏「查看字段」「更换文件」「清空对话」按钮文字折行；已在 `frontend/src/styles/app.css` 补充 `white-space: nowrap` 与顶栏 `flex-wrap: wrap` 并重新构建验证。
   - 联调中发现输入 `DROP TABLE sales` 等写操作或模型拒答问题时，后端返回 HTTP 503 `DEPENDENCY_UNAVAILABLE`；确认系后端 `question_api.py` 将所有 `GenerationError` 统一映射为依赖不可用，已整理反馈给成员 A 修复。
