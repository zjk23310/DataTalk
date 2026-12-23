# B 模块 · 数据概览与深度分析

四个接口对历史会话中的一张表进行只读计算。每次请求显式指定文件、指标和筛选范围，服务端不调用模型，不写入聊天历史。适用于已上传的 CSV 或选定的 Excel 工作表。通过 [会话问答](A-conversation-context.md#8-会话中的深度分析) 发起分析时，A 解析意图、处理澄清并写入历史。两个入口复用相同的校验和计算逻辑。C 负责图表和点击状态。

## 从样例开始

按 [README](../README.md) 启动单进程服务，打开 [Swagger UI](http://127.0.0.1:8000/docs)。通过 `POST /api/files` 上传 [sample_sales.csv](../data/sample_sales.csv)，用返回的 `file_id` 调用 `POST /api/sessions` 创建会话。也可以在已有会话的详情里从 `files` 选表。

下列 PowerShell 示例从项目根目录执行，使用 PowerShell 7 和本地运行的服务。脚本会新建一份样例会话。若只需在现有会话中验证，可直接从 Swagger UI 输入参数。

```powershell
$api = "http://127.0.0.1:8000/api"
$file = Invoke-RestMethod -Method Post -Uri "$api/files" -Form @{file=Get-Item .\data\sample_sales.csv}
$session = Invoke-RestMethod -Method Post -Uri "$api/sessions" -ContentType "application/json" -Body (@{file_id=$file.file_id} | ConvertTo-Json)
$base = "$api/sessions/$($session.session_id)/analysis"
function Invoke-DataTalkAnalysis($Action, $Body) {
    $json = $Body | ConvertTo-Json -Depth 8
    Invoke-RestMethod -Method Post -Uri "$base/$Action" -ContentType "application/json; charset=utf-8" -Body $json
}

$source = @{file_id=$file.file_id}
$metric = $source + @{operation="sum"; measure="订单金额"; filters=@(
    @{field="订单状态"; operator="eq"; value="已完成"}
)}
$period = $metric + @{date_field="订单日期"; month="2026-02"; comparison="mom"}
Invoke-DataTalkAnalysis overview $source
Invoke-DataTalkAnalysis drilldown ($metric + @{group_by=@("商品类别")})
Invoke-DataTalkAnalysis comparison $period
Invoke-DataTalkAnalysis contribution ($period + @{dimension="商品类别"})
```

## 公共契约

请求均为 `POST /api/sessions/{session_id}/analysis/{action}`，请求体为 JSON。以下示例将文件 ID 简写为 `<file_id>`。接口在 [analysis_api.py](../datatalk/analysis_api.py)，模型、筛选和计算在 [analysis.py](../datatalk/analysis.py)。完整请求和响应类型也可从 `/openapi.json` 读取。

| 参数 | 适用范围 | 约定 |
| --- | --- | --- |
| `file_id` | 全部 | 必填，须属于路径中的会话。即使只有一张表也要传 |
| `operation` | 除概览 | 必填，支持 `sum`、`avg`、`min`、`max`、`count`。贡献只支持 `sum` 和 `count` |
| `measure` | 除概览 | 使用原始列名。`count` 省略此项时统计行数，指定后统计该列非空值数。其他操作要求数值列 |
| `filters` | 除概览 | 可选，至多 12 条，全部以 AND 连接。省略表示全表，不隐含“已完成”等业务条件 |
| `filters[].field` | 筛选 | 源表中精确匹配的字段名 |
| `filters[].operator` | 筛选 | `eq/ne/gt/gte/lt/lte` 对应等于、不等于、大于、大于等于、小于、小于等于。`is_null/not_null` 检查空值，`month` 选择自然月 |
| `filters[].value` | 筛选 | 文本不做别名合并。日期用 `YYYY-MM-DD`，月份用 `YYYY-MM`。数值可传数字或十进制字符串。空值操作省略 value 或传 null。文本最长 512 字符 |

成功返回 `status="success"`、`session_id`、`file_id`、`source`（文件名）、`sheet`、`scope`（含默认项的请求）、`warnings` 和 `sql_statements`（按执行顺序排列的已校验 SQL），以及各接口的专属字段。比例用小数表示，例如 0.25 显示为 25%。高精度定点数或大整数可返回字符串。前端应保留原值，不能将 null 转成 0。

指标沿用数据中已有单位。时长只支持已经是数值的字段，需要调用方确认单位与统计范围。这里不计算起止区间、合并重叠记录或换算单位。若原问题使用派生指标、跨表、复杂 SQL 或无法还原的筛选，请先明确范围，避免把简化后的结果当作原问题的下钻。

## 1. 数据概览 `overview`

上传后可直接调用 `POST /api/files/overview`。该入口只接受当前内存中的文件，并核验持久化文件，返回 `session_id: null`。不会创建空会话或改变问答模式。已有会话的页面调用 `POST /api/sessions/{session_id}/analysis/overview`，按当前选中的文件校验归属和内容。两者使用同一请求体。

```json
{"file_id":"<file_id>"}
```

### 表和字段怎么读

[overview.py](../datatalk/overview.py) 使用本地词表、分词、字段类型与已有统计结果生成解释，不增加模型请求或额外 SQL。上传及历史文件元数据只根据列名和类型生成 `suggested_questions`，打开概览后才计算全表统计。

| 字段 | 含义 |
| --- | --- |
| `summary` | 表的可能用途、时间与数值范围、分组取值数、缺失与重复情况。多种场景同时匹配时不指定表的用途 |
| `suggested_questions` | 根据当前表结构生成的中文问题。保留源列名，不从样本行提取筛选值。普通自然语言问题仍可能需要模型和口径确认 |
| `fields[].name` | 原始列名。SQL、下钻和筛选始终使用该值 |
| `fields[].label_zh` | 可选的中文参考名。常见英文支持空格、下划线、连字符及驼峰分词。未识别的英文保留原字段并返回 null |
| `fields[].role` | `identifier` 编号、`dimension` 分类、`date` 日期、`measure` 数值指标、`text` 普通文本。角色是展示建议，原始类型不变 |
| `fields[].description` | 说明该字段适合怎样分析或需要核对什么。数字型编号优先提示去重，日期文本提示检查格式 |

上传[英文成绩样例](../data/sample_scores_en.csv) 后，`studentID`、`Class`、`exam_score`、`examDate` 应分别显示学生编号、班级、考试成绩与考试日期。8 条记录对应 4 个学生编号，整行重复 0 条，1 条成绩缺失（12.5%）。推荐问题“按 Class 分组，exam_score 的平均值是多少？”按两次考试的非空成绩计算，A 班为 90，B 班为 76.67（保留两位）。同一学生多次参加考试可能产生重复编号，不能据此删除整行。比较班级前请确认科目和考试范围。

会话中提问“查看数据概览和缺失值”也会获得相同的解释，表格保留原有九列并在末尾追加“中文参考名”“字段说明”。直接查看概览不会写入聊天记录。用 `tests/test_overview.py` 验证不同场景、英文列名、未知字段、文件切换与会话隔离。

### 统计口径

- `row_count` 为全部导入记录数。`duplicate_count` 为总行数减去整行去重后的行数，相同记录出现三次计两条重复。`duplicate_rate` 以全部行数为分母。比较导入后的类型化值，空值在去重中按相同值处理。后续分析仍使用全部记录。
- `fields` 依原列顺序包含 `name/type/non_null_count/missing_count/missing_rate/distinct_count`。空白单元格导入为 null，数值 0 不是缺失。不同值个数排除 null，缺失率以全部记录为分母。
- 日期和数值列提供 `min/max`，数值列还提供 `sum/mean/histogram`，均排除缺失值。全空列按现有导入规则识别为文本。
- `histogram` 为 `{lower, upper, count}` 数组。最小到最大值等宽分 10 档，左闭右开，最后一档包含最大值，空档保留。常数列只有一个闭区间。各档之和等于非空数。样例为 12 行，重复 0 行，全部订单金额合计 1647。

## 2. 交互式下钻 `drilldown`

`group_by` 必填，传 1 至 3 个互不重复的列名。`month_field` 可指定其中一个日期字段按自然月分组，返回月初日期。先按月份分组可传以下请求。

```json
{
  "file_id":"<file_id>", "operation":"sum", "measure":"订单金额",
  "filters":[{"field":"订单状态","operator":"eq","value":"已完成"}],
  "group_by":["订单日期"], "month_field":"订单日期"
}
```

点击 2026 年 2 月后，把日期的前七位作为月份，保留已完成条件，改按商品类别分组并移除 `month_field`。

```json
{
  "file_id":"<file_id>", "operation":"sum", "measure":"订单金额",
  "filters":[
    {"field":"订单状态","operator":"eq","value":"已完成"},
    {"field":"订单日期","operator":"month","value":"2026-02"}
  ],
  "group_by":["商品类别"]
}
```

响应中与图表相关的部分如下。

```json
{
  "columns":["商品类别","value"],
  "rows":[["食品",320],["家居",120],["文具",100]],
  "row_count":3, "missing_count":0, "message":""
}
```

`rows` 的最后一列是指标，依指标降序、分组键升序排列（D 变更：使用 `month_field` 按月分组时，月份升序优先，其余分组键升序，指标降序用于后续排序）。分组名已占用 `value` 时在指标名尾部添加下划线。`row_count` 统计匹配的原始行，`missing_count` 统计其中的空指标。`sql` 为实际语句，包含用于缺失计数的辅助列。无匹配时返回空数组和提示。

C 可将每层 `scope` 保存在本地栈里。点击“食品”再追加 `{"field":"商品类别","operator":"eq","value":"食品"}`，将 `group_by` 改为 `["销售地区"]`，得到华南 320。点击 null 组用 `is_null`。返回时重发上一层的完整请求。切换会话或文件时清空栈。服务端不从上次点击或聊天内容猜测范围。

## 3. 环比与同比 `comparison`

```json
{
  "file_id":"<file_id>", "operation":"sum", "measure":"订单金额",
  "filters":[{"field":"订单状态","operator":"eq","value":"已完成"}],
  "date_field":"订单日期", "month":"2026-02", "comparison":"mom"
}
```

`date_field` 必须是上传时识别的日期列。`month` 为本期，`mom` 比上一个自然月，`yoy` 比上年同月。两期使用同一套筛选条件，禁止在 `filters` 再限制同一日期列。按各月实际天数取闭区间，自动处理跨年和闰年。仅统计文件中存在的记录，不保证月份已完整采集。日期为空的记录无法归期，响应会提示数量。

样例应得到以下字段。

```json
{
  "baseline":{"start":"2026-01-01","end":"2026-01-31","row_count":2,"missing_count":0,"value":248},
  "current":{"start":"2026-02-01","end":"2026-02-28","row_count":3,"missing_count":0,"value":540},
  "change":292, "change_rate":1.1774193548387097
}
```

变化量为本期值减基期值，变化率为变化量除以带符号的基期值。基期为零时保留差额，变化率返回 null。任一期无记录时该期值、变化量与变化率均为 null。存在记录但指标全空时，非空计数为 0，其他聚合为 null。测试同比可改用 [sales_rich.csv](../data/sales_rich.csv)，选 2026 年 2 月与 2025 年 2 月。

## 4. 变化贡献 `contribution`

对上节请求增加 `"dimension":"商品类别"`。可改用地区、商品名、编号等任一原始列作为维度。合计和计数具有可加性，平均值、极值不提供此拆分。响应包含完整两期对比结果以及下表。

| 商品类别 | baseline | current | change | contribution_rate（百分比展示） |
| --- | ---: | ---: | ---: | ---: |
| 食品 | 160 | 320 | 160 | 54.79% |
| 文具 | null | 100 | 100 | 34.25% |
| 家居 | 88 | 120 | 32 | 10.96% |

- `columns` 和 `rows` 按表中五列返回。按变化量绝对值从大到小排列，绝对值相同则按分组键升序排列。贡献率为分组差额除以总差额，可为负或超过 100%。本例 160 + 100 + 32 = 292。总差额为 0 时仍显示各组变化，贡献率为 null。
- 仅当两期整体都有有效数据，才对单侧未出现的类别按加法零元计算差额，其缺席侧显示 null 并附提示。空维度保留为独立的 null 组。某组在某期存在记录但合计指标全部缺失时，返回 `NOT_ANALYZABLE`，避免将未知金额计为零。任一期整体缺失时返回两期摘要、空明细与提示。
- 该结果说明各项如何组成净变化，不能证明变化原因。需要看某项的原始范围时，向下钻接口传入对应月份、维度和原筛选条件。

## 错误与运行边界

- HTTP 422 表示请求结构、操作枚举、字段长度或多余参数有误，读取 FastAPI 的 `detail`。业务错误使用 `{"status":"error","code":"…","message":"…"}`。400 包括字段不存在、类型不支持、参数组合冲突、无法拆分、执行或资源错误。403 为查询策略拒绝，404 为会话或文件缺失，409 为文件不属于会话、已移除或内容发生变化，408 为超时。
- [data_service.py](../datatalk/data_service.py) 在锁内验证会话归属和文件哈希。分析其他历史文件时按原工作表在临时内存库计算，完成后关闭，保留当前问答文件。分析按请求开始时已验证的快照进行。
- 只接受结构化参数。各条语句分别走 [受控查询](B-query.md)，共享 10 秒查询预算，不包含排队、文件校验及重新导入。单次查询最多 1000 行，分析响应按 JSON 估算上限 2 MiB。超过限制会报错，不自动截取前几组。多列或高基数表可能触发查询、内存或响应限制。

## 测试与复核

从项目根目录运行下列命令。

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_analysis.py
.\.venv\Scripts\python.exe -m pytest -q tests
```

本次离线回归通过 370 项测试及 12 个子测试，其中 [分析测试](../tests/test_analysis.py) 36 项。覆盖销售、成绩、数值时长、Excel 工作表、文件切换与篡改、非法请求、过期预算、结果超限和高精度数值等。5000 行样例使用 Python Decimal 单独逐档计数对照。AnyIO 插件有一条 pytest 弃用警告。

另用 PowerShell 7、单进程 Uvicorn、独立临时数据目录在本机执行了上面的 HTTP 示例。上传和创建会话成功，概览返回 12 行，下钻得到食品 650，环比差额 292，贡献明细依次为 160、100、32。验证后已关闭测试服务并清理临时数据。

Codex 辅助实现、编写测试和核对示例。边界测试发现 38 位定点数再分 10 档时边界可能需要第 39 位，已改为按可表示精度向上取整后比较，保留原展示边界。组员可用上面的 248、540 和三项差额独立复算，并核对缺失月份和单侧类别的展示。测试未评估自然语言识别、图表联动或线上性能。
