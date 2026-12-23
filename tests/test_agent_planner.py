import io
import json
from unittest.mock import patch

import pytest

from datatalk.agent_planner import plan_analysis, validate_plan
from datatalk.sql_generator import Column, GenerationError, TableSchema

CONFIG = {"endpoint": "http://localhost/test", "model": "test", "api_key": "test"}
EXISTING = TableSchema("sales", (Column("日期", "DATE"), Column("应用名称", "VARCHAR"), Column("使用时长", "INTEGER")))
INTERVAL = TableSchema("sales", (Column("应用名称", "VARCHAR"), Column("开始时间", "VARCHAR"), Column("结束时间", "VARCHAR")))
AGGREGATE = {"status": "ready", "steps": [{"tool": "aggregate", "arguments": {"measure": "使用时长", "operation": "sum", "group_by": ["日期", "应用名称"], "measure_kind": "duration"}}]}
INTERVAL_PLAN = {"status": "ready", "steps": [{"tool": "calculate_duration", "arguments": {"start": "开始时间", "end": "结束时间"}}, {"tool": "aggregate", "arguments": {"measure": "duration_seconds", "operation": "sum", "group_by": ["应用名称"], "measure_kind": "duration"}}]}


def test_duration_requires_confirmed_unit_and_keeps_plan():
    with patch("datatalk.agent_planner._request", return_value=AGGREGATE) as model:
        first = plan_analysis("每天各应用用了多久？", EXISTING, **CONFIG)
        assert first["id"] == "input_unit"
        second = plan_analysis("每天各应用用了多久？", EXISTING, confirmed={"input_unit": "minutes"},
                               pending_plan=first["pending_plan"], **CONFIG)
        assert second["id"] == "output_unit"
        final = plan_analysis("每天各应用用了多久？", EXISTING,
                              confirmed={"input_unit": "minutes", "output_unit": "hours"},
                              pending_plan=second["pending_plan"], **CONFIG)
        assert final["steps"][0]["tool"] == "aggregate"
        assert final["confirmed"] == {"input_unit": "minutes", "output_unit": "hours"}
        assert model.call_count == 1


def test_start_end_requires_all_interpretations_before_ready():
    answers = {}
    pending = None
    with patch("datatalk.agent_planner._request", return_value=INTERVAL_PLAN) as model:
        for key, value in [("timezone", "Asia/Shanghai"), ("cross_day", "split"), ("overlap", "separate"), ("unit", "minutes")]:
            result = plan_analysis("各应用用了多久？", INTERVAL, confirmed=answers, pending_plan=pending, **CONFIG)
            assert result["id"] == key
            pending = result["pending_plan"]
            answers[key] = value
        result = plan_analysis("各应用用了多久？", INTERVAL, confirmed=answers, pending_plan=pending, **CONFIG)
        assert result["status"] == "ready"
        assert result["confirmed"] == answers
        assert model.call_count == 1


@pytest.mark.parametrize("plan", [
    {"status": "ready", "steps": [{"tool": "delete_file", "arguments": {}}]},
    {"status": "ready", "steps": [{"tool": "aggregate", "arguments": {"measure": "不存在", "operation": "sum", "group_by": [], "measure_kind": "other"}}]},
    {"status": "ready", "steps": [{"tool": "aggregate", "arguments": {"measure": "应用名称", "operation": "sum", "group_by": [], "measure_kind": "other"}}]},
    {"status": "ready", "steps": [{"tool": "aggregate", "arguments": {"measure": "使用时长", "operation": "sum", "group_by": [], "measure_kind": "duration", "sql": "DROP TABLE sales"}}]},
    {"status": "ready", "steps": [INTERVAL_PLAN["steps"][1], INTERVAL_PLAN["steps"][0]]},
    {"status": "ready", "steps": [AGGREGATE["steps"][0], {"tool": "sort", "arguments": {"field": "使用时长", "direction": "desc"}}]},
    {"status": "ready", "steps": [AGGREGATE["steps"][0], {"tool": "limit", "arguments": {"count": 101}}]},
    {"status": "ready", "steps": [AGGREGATE["steps"][0]] * 6},
])
def test_reject_unregistered_tool_bad_fields_and_unexpected_arguments(plan):
    with pytest.raises(GenerationError):
        validate_plan(plan, EXISTING)


def test_invalid_confirmation_and_no_tool_execution():
    with patch("datatalk.agent_planner._request") as model:
        with pytest.raises(GenerationError):
            plan_analysis("时长", EXISTING, confirmed={"input_unit": "unknown"}, **CONFIG)
        model.assert_not_called()
    with patch("datatalk.agent_planner._request", return_value=AGGREGATE):
        result = plan_analysis("用时", EXISTING, confirmed={"input_unit": "minutes", "output_unit": "minutes"}, **CONFIG)
        assert result["status"] == "ready"
        assert "rows" not in result and "sql" not in result


def test_model_request_contains_metadata_and_no_csv_rows():
    payload = json.dumps({"choices": [{"message": {"content": json.dumps(AGGREGATE)}}]}).encode()
    with patch("datatalk.agent_planner.urlopen", return_value=io.BytesIO(payload)) as send:
        result = plan_analysis("统计各应用的使用时长", EXISTING, **CONFIG)
    request = send.call_args.args[0]
    body = json.loads(request.data)
    user_data = json.loads(body["messages"][1]["content"])
    assert set(user_data) == {"question", "table", "columns"}
    assert [c["name"] for c in user_data["columns"]] == ["日期", "应用名称", "使用时长"]
    assert result["id"] == "input_unit"


def test_generic_composition_filter_aggregate_sort_limit():
    plan = {"status": "ready", "steps": [
        {"tool": "filter", "arguments": {"field": "应用名称", "operator": "eq", "value": "浏览器"}},
        {"tool": "aggregate", "arguments": {"measure": "使用时长", "operation": "sum", "group_by": ["日期"], "measure_kind": "duration"}},
        {"tool": "sort", "arguments": {"field": "value", "direction": "desc"}},
        {"tool": "limit", "arguments": {"count": 5}},
    ]}
    with patch("datatalk.agent_planner._request", return_value=plan):
        result = plan_analysis("浏览器每天的使用时长前五名", EXISTING, confirmed={"input_unit": "minutes", "output_unit": "minutes"}, **CONFIG)
        assert [s["tool"] for s in result["steps"]] == ["filter", "aggregate", "sort", "limit"]
        with pytest.raises(GenerationError, match="筛选值"):
            plan_analysis("各应用使用时长", EXISTING, confirmed={"input_unit": "minutes", "output_unit": "minutes"}, **CONFIG)


def test_duration_then_aggregate_then_sort():
    plan = {"status": "ready", "steps": [*INTERVAL_PLAN["steps"],
        {"tool": "sort", "arguments": {"field": "value", "direction": "desc"}}]}
    answers = {"timezone": "Asia/Shanghai", "cross_day": "split", "overlap": "separate", "unit": "minutes"}
    result = plan_analysis("各应用的时长排名", INTERVAL, confirmed=answers, pending_plan=plan, **CONFIG)
    assert [s["tool"] for s in result["steps"]] == ["calculate_duration", "aggregate", "sort"]


def test_time_hint_cannot_bypass_units_with_other_kind():
    plan = {"status": "ready", "steps": [{"tool": "aggregate", "arguments": {
        "measure": "使用时长", "operation": "sum", "group_by": [], "measure_kind": "other"}}]}
    result = plan_analysis("使用时长是多少？", EXISTING, pending_plan=plan, **CONFIG)
    assert result["id"] == "input_unit"
    assert result["pending_plan"]["steps"][0]["arguments"]["measure_kind"] == "duration"


def test_calculate_duration_exposes_date_for_grouping():
    plan = {"status": "ready", "steps": [
        INTERVAL_PLAN["steps"][0],
        {"tool": "aggregate", "arguments": {
            "measure": "duration_seconds", "operation": "sum",
            "group_by": ["duration_date"], "measure_kind": "duration",
        }},
    ]}
    result = validate_plan(plan, INTERVAL)
    assert result["steps"][1]["arguments"]["group_by"] == ["duration_date"]
    conflict = TableSchema("sales", INTERVAL.columns + (Column("duration_date", "VARCHAR"),))
    with pytest.raises(GenerationError):
        validate_plan(plan, conflict)


WEATHER = TableSchema("sales", (
    Column("日期", "DATE"), Column("城市", "VARCHAR"), Column("温度", "INTEGER"),
))
STUDENT = TableSchema("sales", (
    Column("学号", "VARCHAR"), Column("班级", "VARCHAR"), Column("成绩", "INTEGER"),
))
DETAIL = {"status": "ready", "steps": [
    {"tool": "filter", "arguments": {"field": "城市", "operator": "eq", "value": "甲"}},
    {"tool": "select", "arguments": {"fields": ["日期", "温度"]}},
    {"tool": "sort", "arguments": {"field": "温度", "direction": "desc"}},
    {"tool": "limit", "arguments": {"count": 10}},
]}


def test_detail_plan_is_valid_without_aggregate():
    result = validate_plan(DETAIL, WEATHER)
    assert [step["tool"] for step in result["steps"]] == ["filter", "select", "sort", "limit"]
    assert result["steps"][1]["arguments"] == {"fields": ["日期", "温度"]}


def test_plan_analysis_accepts_detail_without_forcing_aggregate():
    with patch("datatalk.agent_planner._request", return_value=DETAIL) as model:
        result = plan_analysis("甲城市温度最高的10条记录", WEATHER, **CONFIG)
    assert result["status"] == "ready"
    assert "aggregate" not in [step["tool"] for step in result["steps"]]
    assert result["confirmed"] == {}
    model.assert_called_once()


def test_select_and_aggregate_are_mutually_exclusive():
    aggregate = {"tool": "aggregate", "arguments": {
        "measure": "温度", "operation": "max", "group_by": [], "measure_kind": "other",
    }}
    with pytest.raises(GenerationError, match="不能同时"):
        validate_plan({"status": "ready", "steps": [
            DETAIL["steps"][1], aggregate,
        ]}, WEATHER)
    with pytest.raises(GenerationError, match="明细选择"):
        validate_plan({"status": "ready", "steps": [
            {"tool": "calculate_duration", "arguments": {
                "start": "开始时间", "end": "结束时间",
            }},
            {"tool": "select", "arguments": {"fields": ["应用名称"]}},
        ]}, INTERVAL)
    with pytest.raises(GenerationError, match="select（明细）或 aggregate"):
        validate_plan({"status": "ready", "steps": [DETAIL["steps"][0]]}, WEATHER)


def test_select_fields_must_be_unique_real_fields_and_bounded():
    wide = TableSchema("sales", tuple(Column(f"c{i}", "VARCHAR") for i in range(21)))
    cases = [
        {"fields": []},
        {"fields": ["不存在"]},
        {"fields": ["日期", "日期"]},
        {"fields": [f"c{i}" for i in range(21)], "sql": "DROP TABLE sales"},
    ]
    for args in cases:
        with pytest.raises(GenerationError):
            validate_plan({"status": "ready", "steps": [
                {"tool": "select", "arguments": args},
            ]}, wide if "c0" in args.get("fields", []) else WEATHER)
    with pytest.raises(GenerationError, match="最多选择 20"):
        validate_plan({"status": "ready", "steps": [
            {"tool": "select", "arguments": {"fields": [f"c{i}" for i in range(21)]}},
        ]}, wide)


def test_aggregate_operation_type_rules():
    def aggregate(measure, operation):
        return {"status": "ready", "steps": [{"tool": "aggregate", "arguments": {
            "measure": measure, "operation": operation,
            "group_by": [], "measure_kind": "other",
        }}]}

    with pytest.raises(GenerationError, match="最大值/最小值"):
        validate_plan(aggregate("城市", "max"), WEATHER)
    with pytest.raises(GenerationError, match="求和或均值"):
        validate_plan(aggregate("城市", "sum"), WEATHER)
    validate_plan(aggregate("日期", "min"), WEATHER)
    validate_plan(aggregate("城市", "distinct_count"), WEATHER)
    validate_plan(aggregate("城市", "count"), WEATHER)


def test_people_count_requires_distinct_count():
    count_plan = {"status": "ready", "steps": [
        {"tool": "filter", "arguments": {"field": "成绩", "operator": "gte", "value": 60}},
        {"tool": "aggregate", "arguments": {
            "measure": "学号", "operation": "count", "group_by": [], "measure_kind": "other",
        }},
    ]}
    with pytest.raises(GenerationError, match="distinct_count"):
        plan_analysis("成绩达到60分的学生人数", STUDENT, pending_plan=count_plan, **CONFIG)
    distinct_plan = {"status": "ready", "steps": [
        count_plan["steps"][0],
        {"tool": "aggregate", "arguments": {
            "measure": "学号", "operation": "distinct_count",
            "group_by": [], "measure_kind": "other",
        }},
    ]}
    result = plan_analysis("成绩达到60分的学生人数", STUDENT, pending_plan=distinct_plan, **CONFIG)
    assert result["status"] == "ready"
    assert result["confirmed"] == {}


def test_distinct_count_question_does_not_require_duration_units():
    plan = {"status": "ready", "steps": [{"tool": "aggregate", "arguments": {
        "measure": "使用时长", "operation": "distinct_count",
        "group_by": [], "measure_kind": "duration",
    }}]}
    result = plan_analysis("有多少种不同的使用时长？", EXISTING, pending_plan=plan, **CONFIG)
    assert result["status"] == "ready"
    assert result["confirmed"] == {}


def test_top_n_requires_limit_and_explicit_sort_for_superlatives():
    no_limit = {"status": "ready", "steps": [
        DETAIL["steps"][1], DETAIL["steps"][2],
    ]}
    with pytest.raises(GenerationError, match="数量限制"):
        plan_analysis("甲城市温度最高的10天", WEATHER, pending_plan=no_limit, **CONFIG)
    no_sort = {"status": "ready", "steps": [
        DETAIL["steps"][1], DETAIL["steps"][3],
    ]}
    with pytest.raises(GenerationError, match="排序"):
        plan_analysis("甲城市温度最高的10天", WEATHER, pending_plan=no_sort, **CONFIG)


CONTEXT_PLAN = {
    "status": "ready",
    "steps": [
        {"tool": "filter", "arguments": {"field": "应用名称", "operator": "eq", "value": "浏览器"}},
        AGGREGATE["steps"][0],
    ],
}


def context(*, confirmed=None):
    return {
        "question": "只看浏览器",
        "plan": CONTEXT_PLAN,
        "filters": [{"field": "应用名称", "operator": "eq", "value": "浏览器"}],
        "confirmed": confirmed or {},
    }


def test_context_inherits_filter_value_and_duration_confirmations():
    follow = {
        "status": "ready",
        "steps": [
            {"tool": "filter", "arguments": {"field": "应用名称", "operator": "eq", "value": "浏览器"}},
            AGGREGATE["steps"][0],
        ],
    }
    with patch("datatalk.agent_planner._request", return_value=follow) as model:
        result = plan_analysis(
            "换成分钟显示", EXISTING,
            context=context(confirmed={"input_unit": "minutes", "output_unit": "hours"}),
            **CONFIG,
        )
    assert result["status"] == "ready"
    assert result["confirmed"] == {"input_unit": "minutes", "output_unit": "minutes"}
    assert model.call_args.kwargs["context"]["filters"] == [
        {"field": "应用名称", "operator": "eq", "value": "浏览器"}]


def test_context_does_not_allow_unverified_new_filter_value():
    bad = {
        "status": "ready",
        "steps": [
            {"tool": "filter", "arguments": {"field": "应用名称", "operator": "eq", "value": "不存在"}},
            AGGREGATE["steps"][0],
        ],
    }
    with patch("datatalk.agent_planner._request", return_value=bad):
        with pytest.raises(GenerationError, match="可信历史上下文"):
            plan_analysis("换成分钟显示", EXISTING, context=context(), **CONFIG)


def test_model_context_payload_is_compact_and_has_no_rows_or_sql():
    payload = json.dumps({"choices": [{"message": {"content": json.dumps(CONTEXT_PLAN)}}]}).encode()
    with patch("datatalk.agent_planner.urlopen", return_value=io.BytesIO(payload)) as send:
        plan_analysis("只看浏览器", EXISTING, context=context(), **CONFIG)
    body = json.loads(send.call_args.args[0].data)
    user_data = json.loads(body["messages"][1]["content"])
    assert set(user_data) == {"question", "table", "columns", "context"}
    assert set(user_data["context"]) == {"question", "scope", "filters", "plan", "confirmed"}
    assert "rows" not in user_data["context"] and "sql" not in user_data["context"]
