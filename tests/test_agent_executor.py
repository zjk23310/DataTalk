from pathlib import Path

import pytest

from datatalk import database
from datatalk.agent_executor import execute_plan
from datatalk.data_service import upload_csv
from datatalk.errors import DataError

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = (ROOT / "data/sample_sales.csv").read_bytes()


@pytest.fixture
def sample_file():
    return upload_csv("sample_sales.csv", SAMPLE)["file_id"]


def aggregate(**overrides):
    arguments = {
        "measure": "订单金额",
        "operation": "sum",
        "group_by": ["商品类别"],
        "measure_kind": "other",
    }
    arguments.update(overrides)
    return {"tool": "aggregate", "arguments": arguments}


def plan(*steps, **extra):
    return {"status": "ready", "steps": list(steps), **extra}


def test_filter_aggregate_sort_limit(sample_file):
    result = execute_plan(sample_file, plan(
        {"tool": "filter", "arguments": {"field": "订单状态", "operator": "eq", "value": "已完成"}},
        aggregate(),
        {"tool": "sort", "arguments": {"field": "value", "direction": "desc"}},
        {"tool": "limit", "arguments": {"count": 2}},
    ))
    assert result["status"] == "success"
    assert result["columns"] == ["商品类别", "value"]
    assert result["rows"] == [["食品", 650], ["家居", 532]]
    assert result["source"] == "sample_sales.csv"
    assert result["message"] == "空值排在最后；并列时按 商品类别 升序，仅返回前 2 行。"


def test_filter_value_is_escaped_as_literal(sample_file):
    result = execute_plan(sample_file, plan(
        {"tool": "filter", "arguments": {
            "field": "商品类别", "operator": "eq", "value": "食品' OR '1'='1",
        }},
        aggregate(),
    ))
    assert result["status"] == "success"
    assert result["rows"] == []
    assert "无数据" in result["message"]


def test_multiple_filters_count_and_avg(sample_file):
    filters = [
        {"tool": "filter", "arguments": {"field": "订单状态", "operator": "eq", "value": "已完成"}},
        {"tool": "filter", "arguments": {"field": "商品类别", "operator": "eq", "value": "食品"}},
    ]
    count = execute_plan(sample_file, plan(
        *filters, aggregate(measure="订单编号", operation="count", group_by=[]),
    ))
    assert count["columns"] == ["value"]
    assert count["rows"] == [[4]]

    average = execute_plan(sample_file, plan(
        *filters, aggregate(operation="avg", group_by=[]),
    ))
    assert average["rows"] == [[162.5]]


def test_accepts_planner_ready_plan_with_confirmed(sample_file):
    result = execute_plan(sample_file, plan(
        aggregate(),
        {"tool": "sort", "arguments": {"field": "value", "direction": "desc"}},
        confirmed={"unit": "minutes"},
    ))
    assert result["rows"] == [["食品", 785], ["家居", 532], ["文具", 330]]


def test_duration_unit_confirmation_required_before_execution():
    file_id = upload_csv("time.csv", "应用,使用时长\n浏览器,120\n".encode())["file_id"]
    candidate = plan(aggregate(measure="使用时长", group_by=["应用"], measure_kind="duration"),
                     confirmed={"input_unit": "minutes"})
    with pytest.raises(DataError) as err:
        execute_plan(file_id, candidate)
    assert err.value.code == "INVALID_ARGUMENT"
    assert "原始单位和输出单位" in err.value.message


@pytest.mark.parametrize("candidate", [
    plan(aggregate(measure="不存在")),
    plan({"tool": "filter", "arguments": {"field": "不存在", "operator": "eq", "value": "x"}}, aggregate()),
    plan(aggregate(group_by=["不存在"])),
    plan(aggregate(), {"tool": "sort", "arguments": {"field": "不存在", "direction": "desc"}}),
])
def test_reject_unknown_fields(sample_file, candidate):
    with pytest.raises(DataError) as err:
        execute_plan(sample_file, candidate)
    assert err.value.code == "INVALID_ARGUMENT"
    assert err.value.message


@pytest.mark.parametrize("candidate", [
    plan({"tool": "delete_file", "arguments": {}}),
    plan(aggregate(sql="DROP TABLE sales")),
    {"status": "ready", "steps": [aggregate()], "sql": "DROP TABLE sales"},
])
def test_reject_illegal_tool_or_extra_sql(sample_file, candidate):
    with pytest.raises(DataError) as err:
        execute_plan(sample_file, candidate)
    assert err.value.code == "INVALID_ARGUMENT"
    assert err.value.message


@pytest.mark.parametrize("count", [0, 101])
def test_reject_limit_outside_bounds(sample_file, count):
    with pytest.raises(DataError) as err:
        execute_plan(sample_file, plan(aggregate(), {"tool": "limit", "arguments": {"count": count}}))
    assert err.value.code == "INVALID_ARGUMENT"
    assert "1 至 100" in err.value.message


def test_result_row_limit_is_enforced(sample_file, monkeypatch):
    monkeypatch.setattr(database, "MAX_ROWS", 1)
    with pytest.raises(DataError) as err:
        execute_plan(sample_file, plan(aggregate()))
    assert err.value.code == "RESOURCE_EXCEEDED"
    assert err.value.message


def test_unknown_file_is_rejected():
    with pytest.raises(DataError) as err:
        execute_plan("missing-file-id", plan(aggregate()))
    assert err.value.http_status == 404
    assert err.value.code == "INVALID_ARGUMENT"
