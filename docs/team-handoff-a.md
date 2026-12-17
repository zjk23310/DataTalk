# 模块交接说明

这份说明供 B、C、D 了解 A 已完成的工作和后续联调方式。当前状态：**可以使用样例表结构完成澄清并生成 SQL；上传、SQL 安全校验和执行、HTTP 接口与前端尚未完成。**

## 已完成的工作

1. 在 `datatalk/sql_generator.py` 实现模型调用：输入中文问题及表名、字段名、字段类型，输出模型生成的 SQL；已用 DeepSeek API 进行真实调用。
2. 在 `datatalk/clarification.py` 实现针对样例销售表的规则：对含糊的“销量”询问销售数量还是销售金额；对未指定订单状态的销售额或销量问题，询问仅已完成订单还是全部订单。澄清可能连续出现两次。
3. 实现命令行交互 `python -m datatalk '问题'`，本地 `.env` 可配置模型服务。程序向模型发送问题、表结构和确认的口径，不发送 CSV 数据行；问题与字段名本身仍可能包含敏感信息。
4. 添加本地自动化测试和真实模型测试记录，见 [中文问题转 SQL 测试](model-test-2026-12-17.md)及[澄清测试](clarification-test-2026-12-17.md)。

## 当前问题和后续工作

- 真实测试中，用户选择“销售金额”时，模型两次仍对 `销售数量` 求和；有澄清不代表 SQL 已遵守口径。后续 A 需要设计口径一致性校验、处理不一致情况，并回归测试。
- 澄清目前只覆盖上述有限规则，不保证发现所有歧义；规则依赖样例表中的 `销售数量`、`订单金额` 和 `订单状态` 等字段名。
- SQL 执行失败后自动修复一次尚未实现。A 需在与 B 确定错误接口后开发。
- 模型返回的是待校验 SQL，不是查询成功结果；不能直接展示为可信结论，更不能跳过安全校验直接执行。

## B：数据处理与安全查询

1. 实现 CSV 上传及解析，提供实际表名、字段名和类型；与 A 一起确认这些信息如何转换为 `TableSchema` 和 `Column`。目前 A 固定使用 `SAMPLE_SALES_SCHEMA`，表名为 `sales`，尚未接入上传结果。
2. 实现 SQL 安全检查和 DuckDB 查询，限制只读查询及外部访问、控制资源并返回明确错误。模型生成结果必须先经过 B 的校验才能执行。
3. 约定成功结果与错误格式：至少包括结果列、行、错误类型和可安全返回给 A 的错误信息。明确超时、结果行数及表名映射；执行错误中如包含原始数据或敏感信息，不应直接发给模型。
4. 与 A 使用模拟数据联调。A 修复口径一致性问题之前，对“销售金额”选择要人工核对 SQL 使用的字段。

## C：前端与交互

1. 开发上传、数据概览、提问、澄清、结果和错误页面；可以先使用模拟响应，不必等待后端全部完成。
2. 遇到澄清时展示问题与选项，提交选项**键**而不是显示文字。当前有 `metric`（`quantity` / `amount`）和 `order_status`（`completed` / `all`）。一个问题可能要求用户连续选择两次。
3. 展示查询结果时保留用户确认口径、数据来源和 SQL。前端应区分“需要澄清”“SQL 已生成”“查询成功”和“处理失败”；SQL 生成不等于查询成功。
4. 与后端一起确定会话保存、取消和异常提示。当前只有 Python 函数和命令行交互，**尚无可直接调用的 HTTP 路由**。

## D：评估与项目整合

1. 基于模拟数据建立测试问题与独立核对的标准结果，覆盖销量指标、订单状态、汇总、筛选、分组、排序、日期、缺失字段和无法回答的问题。标准答案应在实验前确定并由另一位成员复核。
2. 将现有四组澄清实验的失败案例纳入回归测试：数量/金额 × 已完成/全部订单。记录 SQL 是否使用正确字段和状态、实际结果、模型配置与失败原因；不要把少量测试结果描述成整体准确率。
3. A、B、C 联调后，在真实 DuckDB 环境重新评估执行结果、安全拦截和异常提示；此前 SQLite 测试仅是初步对照。
4. 整理原设计到当前范围的变化、PoC 决策及结果、AI 工具使用和人工审查、剩余风险与各成员实际贡献，准备提交和展示材料。

## 模块接口：供后端联调

以下为当前 Python 函数调用示例，不是已存在的 HTTP API：

```python
from datatalk.clarification import process_question
from datatalk.config import load_config
from datatalk.sql_generator import SAMPLE_SALES_SCHEMA

config = load_config()
question = "各商品的销量分别是多少？"
answers = {}

def ask():
    return process_question(
        question, SAMPLE_SALES_SCHEMA, answers=answers,
        endpoint=config["DATATALK_LLM_ENDPOINT"],
        model=config["DATATALK_LLM_MODEL"],
        api_key=config["DATATALK_LLM_API_KEY"],
    )

first = ask()                         # clarification_required，id 为 metric
answers[first["id"]] = "amount"       # 模拟用户选择销售金额
second = ask()                        # clarification_required，id 为 order_status
answers[second["id"]] = "completed"   # 模拟用户选择仅已完成订单
result = ask()                        # sql_generated，包含 sql、message、clarifications
```

调用方必须在每一步保存并绑定同一问题、表结构和已确认答案；无效选项或模型调用问题会抛出 `GenerationError`。多用户场景的会话隔离、澄清标识及过期机制尚未实现。具体 HTTP 约定见 [接口草案](api-draft.md)，仍需 A、B、C 共同敲定。

## 本地运行

Python 3.10 及以上，复制 `.env.example` 为 `.env` 并填写各自的模型配置与密钥，然后运行：

```powershell
python -m datatalk '各商品的销量分别是多少？'
python -m unittest discover -s tests -v
```

`.env` 被 Git 忽略，团队成员各自配置；不要在聊天、代码或提交中分享真实 API Key。上述生成模块及测试报告是否已提交和推送，以仓库实际状态为准。
