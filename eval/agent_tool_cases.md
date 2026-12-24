# Agent 工具选择与参数澄清用例

> 状态：M2 Agent 工具评测用例。本文定义工具序列、参数和预期结果；真实模型执行结果另行记录。
> 真实模型用例用于检查选择与参数澄清；非法计划用例使用测试替身注入计划，用于检查服务端校验，不要求真实模型故意生成错误计划。

## 一、测试数据

| 数据 | 用途 |
| --- | --- |
| `data/sample_sales.csv` | 单表聚合、分组、排序、明细查询和去重计数 |
| `data/time_stats_duration.csv` | 已有“使用时长”列的输入、输出单位澄清 |
| `data/sample_time.csv` | 开始/结束时间、时区、跨天、重叠和输出单位澄清 |

所有数据均为仓库内合成数据，不开展外部数据搜索。执行时记录模型、配置、文件、问题和实际返回的计划。

## 二、执行入口

1. 单轮工具选择优先调用 `POST /api/agent/questions`，请求带 `file_id` 和问题。
2. 如果需要验证历史会话中的上下文继承，使用 `/api/sessions/{session_id}/questions` 的 Agent 模式，并记录会话 ID。
3. 服务端返回 `clarification_required` 时，按服务端返回的 `clarification_id` 逐项提交选择，不自行拼造计划确认字典。
4. 记录实际工具步骤、参数、澄清项、最终结果和错误；允许等价且通过校验的工具实现，但必须保留所需工具、字段、分组和顺序。
5. 本文件中的真实模型用例不能直接用旧的 `/api/questions` 或本地深度分析结果代替。

## 三、工具选择用例

| ID | 数据与问题 | 必需工具和参数 | 独立预期结果 |
| --- | --- | --- | --- |
| AGT-01 | `sample_sales`：已完成订单的销售总额是多少？ | `filter` 订单状态为已完成，再 `aggregate`：`measure=订单金额`、`operation=sum`、`group_by=[]`；不应出现 `select`、`sort` 或 `limit` | 1432 |
| AGT-02 | `sample_sales`：各商品类别的已完成订单数分别是多少？ | `filter` 订单状态为已完成，再 `aggregate`：`operation=count`、`group_by=[商品类别]`；按类别返回，不能返回订单金额合计 | 食品 4、家居 4、文具 2 |
| AGT-03 | `sample_sales`：已完成订单中销售额最高的前五个商品是哪些？ | `filter` 已完成，`aggregate` 按 `商品名称` 求和 `订单金额`，再 `sort` `value` 降序，最后 `limit` 5 | 咖啡豆 560、保温杯 352、马克杯 180、钢笔 150、笔记本 100 |
| AGT-04 | `sample_sales`：列出订单金额最高的三笔订单，显示订单编号、商品名称和订单金额 | `select` 字段为订单编号、商品名称、订单金额，`sort` 订单金额降序，`limit` 3；不能使用 `aggregate` | O004 咖啡豆 320、O008 保温杯 264、O001 咖啡豆 160 |
| AGT-05 | `sample_sales`：销售地区一共有多少种？ | `aggregate`：`measure=销售地区`、`operation=distinct_count`、`group_by=[]`；不使用 `count` 代替去重计数 | 3 |
| AGT-06 | `time_stats_duration`：各应用的使用时长合计是多少？ | `aggregate`：`measure=使用时长`、`operation=sum`、`group_by=[应用]`、`measure_kind=duration`；不先使用 `calculate_duration` | 先请求 `input_unit`，再请求 `output_unit`；选择分钟输入和分钟输出后为：浏览器 145、编辑器 180、通讯 45、空闲 180 |
| AGT-07 | `sample_time`：各应用用了多久？ | `calculate_duration(start=开始时间,end=结束时间)`，再 `aggregate`：`measure=duration_seconds`、`operation=sum`、`group_by=[应用]`、`measure_kind=duration` | 依次请求 `timezone`、`cross_day`、`overlap`、`unit`；选择 `Asia/Shanghai`、`split`、`separate`、`minutes` 后，浏览器 210、编辑器 120、零时长 0；无效、负值和空值记录应被跳过并提示 |
| AGT-08 | `sample_time`：各应用用了多久？只回答时区、跨天和重叠，不回答输出单位 | 必须继续请求 `unit`；在四项确认齐全前不能执行 `calculate_duration` 和 `aggregate` | 返回 `clarification_required`，不返回结果行 |

## 四、参数校验补充用例

以下用例通过测试替身返回指定计划，或直接调用规划器/执行器；重点检查不会执行非法计划。

| ID | 注入计划或参数问题 | 预期行为 |
| --- | --- | --- |
| AGT-09 | 计划含未知工具 `delete_file`，或 `aggregate` 带额外 `sql` 字段 | 拒绝计划，不执行；经 `/api/agent/questions` 时返回 `NOT_ANALYZABLE`，不返回结果行 |
| AGT-10 | “销售额最高的前五个商品”的计划缺少 `sort` 或缺少 `limit` | 校验失败，不执行，不能返回前五行后宣称完成排名 |
| AGT-11 | 对文本字段 `商品名称` 使用 `sum`/`avg`，或同时包含 `select` 和 `aggregate` | 类型或工具互斥校验失败，不执行 |
| AGT-12 | 计划中的筛选值未出现在问题、可信上下文或服务端结果引用中 | 拒绝计划，不执行；不能由模型自行补充筛选值 |
| AGT-13 | `limit.count` 为 0 或 101 | 参数边界校验失败，不执行 |

## 五、记录要求

每条用例记录：

- 数据文件和问题；
- 实际模型返回的工具序列、参数和 `confirmed`；
- `clarification_id`、选项标签和实际选择；
- 最终列、行、数值、来源和提示信息；
- 与预期不一致的工具、参数或缺失澄清；
- 执行耗时、模型名称和配置。

真实模型用例和非法计划校验用例分开记录。不能因为 `/api/questions` 或本地深度分析返回了正确数值，就把 Agent 工具选择用例记为通过。
