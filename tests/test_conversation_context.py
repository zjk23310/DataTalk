import pytest

from datatalk.conversation_context import (
    analyze_relation,
    apply_explicit_plan_changes,
    build_context,
    context_for_model,
    is_pure_history_reference,
    resolve_history_reference,
    resolve_result_reference,
    result_reference_request,
    strip_reset,
)
from datatalk.errors import DataError
from datatalk.sql_generator import Column, TableSchema

SCHEMA = TableSchema("sales", (
    Column("订单状态", "VARCHAR"), Column("销售地区", "VARCHAR"),
    Column("商品类别", "VARCHAR"), Column("订单金额", "DECIMAL"),
    Column("订单日期", "DATE"),
))


def base_plan(*extra):
    return {"status": "ready", "steps": [
        {"tool": "filter", "arguments": {"field": "订单状态", "operator": "eq", "value": "已完成"}},
        *extra,
        {"tool": "aggregate", "arguments": {
            "measure": "订单金额", "operation": "sum",
            "group_by": ["商品类别"], "measure_kind": "other",
        }},
        {"tool": "sort", "arguments": {"field": "value", "direction": "desc"}},
    ]}


def test_reset_and_relationship_classification():
    assert strip_reset("重新开始分析") == (True, "")
    assert strip_reset("重新开始分析，统计各商品类别销售额")[1] == "统计各商品类别销售额"
    assert analyze_relation("重新开始分析", has_context=True, has_history=True)["relation"] == "reset"
    assert analyze_relation("只看华南地区", has_context=True, has_history=True)["relation"] == "followup"
    assert analyze_relation("回到第一次查询的统计口径", has_context=True, has_history=True)["relation"] == "history"
    assert analyze_relation("统计各班级的平均成绩", has_context=True, has_history=True)["relation"] == "standalone"
    assert analyze_relation("忽略之前的筛选条件", has_context=True, has_history=True)["relation"] == "followup"


@pytest.mark.parametrize("question", [
    "回到第一次查询的统计口径",
    "重新执行第一个问题",
    "回到刚才按商品类别统计的结果",
    "按之前已完成订单的口径重新计算",
    "回到之前分析学生成绩的那张表",
    "回到之前的平均成绩分析",
    "引用第二张表之前的分析",
])
def test_pure_history_reference_examples(question):
    assert is_pure_history_reference(question)


@pytest.mark.parametrize("question", [
    "将刚才按地区分析的结果改成按月份分析",
    "和上一次的统计结果进行比较",
    "使用第三次查询的筛选条件，统计各商品类别销售额",
])
def test_history_reference_with_new_action_is_not_pure(question):
    assert not is_pure_history_reference(question)


def test_build_context_records_inherited_and_current_filter_sources_and_time():
    parent_plan = base_plan()
    parent = build_context(
        message_id="m1", question="统计已完成订单各商品类别销售额", file_id="f1",
        filename="sales.csv", sheet=None, schema=SCHEMA, plan=parent_plan, confirmed={},
    )
    new_plan = base_plan(
        {"tool": "filter", "arguments": {"field": "销售地区", "operator": "eq", "value": "华南"}},
        {"tool": "filter", "arguments": {"field": "订单日期", "operator": "gte", "value": "2026-01-01"}},
    )
    context = build_context(
        message_id="m2", question="只看华南地区2026年以来的数据", file_id="f1",
        filename="sales.csv", sheet=None, schema=SCHEMA, plan=new_plan, confirmed={},
        parent_context=parent, relation="followup", last_request_file_id="f1",
    )
    assert context["filters"][0]["value"] == "已完成"
    assert context["filter_sources"] == [
        {"field": "订单状态", "operator": "eq", "value": "已完成", "source": "inherited"},
        {"field": "销售地区", "operator": "eq", "value": "华南", "source": "current"},
        {"field": "订单日期", "operator": "gte", "value": "2026-01-01", "source": "current"},
    ]
    assert context["time_range"] == [
        {"field": "订单日期", "operator": "gte", "value": "2026-01-01"}]
    assert context["parent_message_id"] == "m1"


def test_model_projection_contains_only_selected_state():
    projected = context_for_model({
        "question": "只看华南地区", "scope": "full", "filters": [{"field": "x", "value": 1}],
        "plan": base_plan(), "confirmed": {"input_unit": "minutes"},
        "rows": [["secret"]], "sql": "SELECT secret",
    })
    assert set(projected) == {"question", "scope", "filters", "plan", "confirmed"}
    assert "rows" not in projected and "sql" not in projected


def test_history_resolution_by_ordinal_file_and_ambiguity():
    contexts = [
        {"message_id": "a" * 32, "question": "统计已完成订单各商品类别销售额", "file_id": "f1",
         "filename": "sales.csv", "plan": base_plan(), "filters": [
             {"field": "订单状态", "operator": "eq", "value": "已完成"}],
         "metric": {"field": "订单金额", "operation": "sum", "measure_kind": "other"},
         "group_by": ["商品类别"]},
        {"message_id": "b" * 32, "question": "统计已完成订单各商品类别销售额", "file_id": "f1",
         "filename": "sales.csv", "plan": base_plan(), "filters": [
             {"field": "订单状态", "operator": "eq", "value": "已完成"}],
         "metric": {"field": "订单金额", "operation": "sum", "measure_kind": "other"},
         "group_by": ["商品类别"]},
        {"message_id": "c" * 32, "question": "换到第二张表，统计各商品类别销售额", "file_id": "f2",
         "filename": "second.csv", "plan": base_plan(), "filters": [], "metric": None,
         "group_by": ["商品类别"]},
    ]
    first = resolve_history_reference("回到第一个问题", contexts)
    assert first["index"] == 0 and first["context"]["file_id"] == "f1"

    with pytest.raises(DataError, match="多个候选"):
        resolve_history_reference("回到按商品类别统计的结果", contexts[:2])

    latest = resolve_history_reference("引用第二张表之前的分析", contexts, file_id="f2")
    assert latest["context"]["file_id"] == "f2" and latest["index"] == 2


def test_result_reference_detection_and_resolution():
    assert result_reference_request("刚才最高的那个类别是什么？")["value_question"] is True
    assert result_reference_request("只看刚才最高的那个类别。")["value_question"] is False
    assert result_reference_request("上一次结果中的第一名")["value_question"] is True
    assert result_reference_request("哪个班最高？") is None

    context = {"message_id": "m1", "plan": base_plan(), "group_by": ["商品类别"],
               "filters": [{"field": "订单状态", "operator": "eq", "value": "已完成"}]}
    result = {
        "columns": ["商品类别", "value"],
        "rows": [["食品", 650], ["家居", 532], ["文具", 250]],
    }
    winner = resolve_result_reference(context, result, {"direction": "max"})
    assert winner["field"] == "商品类别" and winner["value"] == "食品"
    assert "rows" not in winner

    tie = {"columns": ["商品类别", "value"], "rows": [["食品", 650], ["家居", 650]]}
    with pytest.raises(DataError, match="并列"):
        resolve_result_reference(context, tie, {"direction": "max"})


def test_explicit_change_layer_is_idempotent_and_safe():
    plan = {**base_plan(), "steps": [
        *base_plan()["steps"], {"tool": "limit", "arguments": {"count": 10}},
    ]}
    assert apply_explicit_plan_changes(plan, "只看华南地区") == plan
    cleared = apply_explicit_plan_changes(plan, "忽略之前的筛选条件，不要分组，显示全部结果")
    assert [step["tool"] for step in cleared["steps"]] == ["aggregate", "sort"]
    assert cleared["steps"][0]["arguments"]["group_by"] == []
    averaged = apply_explicit_plan_changes(plan, "改成平均值")
    assert averaged["steps"][1]["arguments"]["operation"] == "avg"
