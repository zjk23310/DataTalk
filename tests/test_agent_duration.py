from pathlib import Path
from unittest.mock import patch

import pytest

from datatalk import database
from datatalk.agent_executor import execute_plan
from datatalk.data_service import upload_csv
from datatalk.errors import DataError

ROOT = Path(__file__).resolve().parents[1]
TIME_CSV = (ROOT / "data/sample_time.csv").read_bytes()
OFFSET_CSV = (ROOT / "data/sample_time_offsets.csv").read_bytes()
SALES_CSV = (ROOT / "data/sample_sales.csv").read_bytes()
CONFIRMED = {
    "timezone": "Asia/Shanghai",
    "cross_day": "split",
    "overlap": "separate",
    "unit": "minutes",
}


@pytest.fixture
def time_file():
    return upload_csv("sample_time.csv", TIME_CSV)["file_id"]


@pytest.fixture
def offset_file():
    return upload_csv("sample_time_offsets.csv", OFFSET_CSV)["file_id"]


def answers(**overrides):
    result = dict(CONFIRMED)
    result.update(overrides)
    return result


def calculate_duration(start="开始时间", end="结束时间"):
    return {"tool": "calculate_duration", "arguments": {"start": start, "end": end}}


def aggregate(group_by, operation="sum", measure="duration_seconds"):
    return {"tool": "aggregate", "arguments": {
        "measure": measure,
        "operation": operation,
        "group_by": group_by,
        "measure_kind": "duration",
    }}


def sort(field, direction="asc"):
    return {"tool": "sort", "arguments": {"field": field, "direction": direction}}


def make_plan(steps, confirmed=None):
    plan = {"status": "ready", "steps": list(steps)}
    if confirmed is not None:
        plan["confirmed"] = confirmed
    return plan


def test_normal_duration_group_and_sort(time_file):
    result = execute_plan(time_file, make_plan([
        {"tool": "filter", "arguments": {"field": "应用", "operator": "eq", "value": "浏览器"}},
        calculate_duration(),
        aggregate(["应用"]),
        sort("value", "desc"),
    ], answers(cross_day="start_day")))
    assert result["status"] == "success"
    assert result["columns"] == ["应用", "value"]
    assert result["rows"] == [["浏览器", 210.0]]
    assert result["source"] == "sample_time.csv"
    assert result["message"] == ""


@pytest.mark.parametrize("cross_day, expected", [
    ("split", [["2026-01-01", 240.0], ["2026-01-02", 90.0]]),
    ("start_day", [["2026-01-01", 270.0], ["2026-01-02", 60.0]]),
])
def test_cross_day_attribution(time_file, cross_day, expected):
    result = execute_plan(time_file, make_plan(
        [calculate_duration(), aggregate(["duration_date"]), sort("duration_date")],
        answers(cross_day=cross_day),
    ))
    assert result["rows"] == expected


def test_overlap_separate_and_union(time_file):
    steps = [calculate_duration(), aggregate(["应用"]), sort("value", "desc")]
    separate = execute_plan(time_file, make_plan(steps, answers(cross_day="split", overlap="separate")))
    union = execute_plan(time_file, make_plan(steps, answers(cross_day="split", overlap="union")))
    assert separate["rows"] == [["浏览器", 210.0], ["编辑器", 120.0], ["零时长", 0.0]]
    assert union["rows"] == [["浏览器", 180.0], ["编辑器", 120.0], ["零时长", 0.0]]


@pytest.mark.parametrize("unit, expected", [
    ("seconds", 7200.0),
    ("minutes", 120.0),
    ("hours", 2.0),
])
def test_unit_conversion(time_file, unit, expected):
    result = execute_plan(time_file, make_plan([
        {"tool": "filter", "arguments": {"field": "应用", "operator": "eq", "value": "编辑器"}},
        calculate_duration(),
        aggregate(["应用"]),
    ], answers(unit=unit, cross_day="start_day")))
    assert result["rows"] == [["编辑器", expected]]


@pytest.mark.parametrize("timezone", ["UTC", "Asia/Shanghai"])
def test_supported_timezones_run(time_file, timezone):
    result = execute_plan(time_file, make_plan([
        {"tool": "filter", "arguments": {"field": "应用", "operator": "eq", "value": "编辑器"}},
        calculate_duration(),
        aggregate(["应用"]),
    ], answers(timezone=timezone, cross_day="start_day")))
    assert result["rows"] == [["编辑器", 120.0]]


def test_invalid_null_and_negative_rows_are_skipped_and_reported(time_file):
    result = execute_plan(time_file, make_plan(
        [calculate_duration(), aggregate(["应用"]), sort("value", "desc")],
        answers(cross_day="start_day"),
    ))
    assert result["rows"] == [["浏览器", 210.0], ["编辑器", 120.0], ["零时长", 0.0]]
    assert result["message"] == "已跳过 3 条空值或无法解析的时间记录、1 条结束早于开始的记录。"


@pytest.mark.parametrize("confirmed", [
    None,
    {"timezone": "UTC", "cross_day": "split", "overlap": "separate"},
    {"timezone": "Mars", "cross_day": "split", "overlap": "separate", "unit": "minutes"},
    {"timezone": "UTC", "cross_day": "split", "overlap": "separate", "unit": "minutes", "extra": "x"},
])
def test_missing_or_invalid_confirmations_are_rejected_without_execution(time_file, confirmed):
    with patch("datatalk.agent_executor.execute_query") as run:
        with pytest.raises(DataError) as err:
            execute_plan(time_file, make_plan([calculate_duration(), aggregate(["应用"])], confirmed))
    run.assert_not_called()
    assert err.value.code == "INVALID_ARGUMENT"
    assert "确认" in err.value.message


@pytest.mark.parametrize("candidate", [
    make_plan([calculate_duration("不存在", "结束时间"), aggregate(["应用"])], CONFIRMED),
    make_plan([calculate_duration("开始时间", "开始时间"), aggregate(["应用"])], CONFIRMED),
    make_plan([calculate_duration(), aggregate(["不存在"])], CONFIRMED),
])
def test_invalid_duration_fields_are_rejected(time_file, candidate):
    with pytest.raises(DataError) as err:
        execute_plan(time_file, candidate)
    assert err.value.code == "INVALID_ARGUMENT"
    assert err.value.message


def test_duration_plan_must_aggregate_duration_seconds():
    file_id = upload_csv("sample_sales.csv", SALES_CSV)["file_id"]
    candidate = make_plan([
        calculate_duration("订单日期", "商品名称"),
        {"tool": "aggregate", "arguments": {
            "measure": "订单金额", "operation": "sum",
            "group_by": ["商品类别"], "measure_kind": "other",
        }},
    ], CONFIRMED)
    with pytest.raises(DataError) as err:
        execute_plan(file_id, candidate)
    assert err.value.code == "INVALID_ARGUMENT"
    assert "duration_seconds" in err.value.message


def test_group_by_calculated_duration_is_not_supported(time_file):
    with pytest.raises(DataError) as err:
        execute_plan(time_file, make_plan([calculate_duration(), aggregate(["duration_seconds"])], CONFIRMED))
    assert err.value.code == "NOT_SUPPORTED"
    assert err.value.message


def test_duration_result_row_limit_is_enforced(time_file, monkeypatch):
    monkeypatch.setattr(database, "MAX_ROWS", 1)
    with pytest.raises(DataError) as err:
        execute_plan(time_file, make_plan(
            [calculate_duration(), aggregate(["应用"])],
            answers(cross_day="start_day"),
        ))
    assert err.value.code == "RESOURCE_EXCEEDED"
    assert err.value.message


def test_date_columns_are_treated_as_local_midnight():
    file_id = upload_csv("dates.csv", "应用,开始日期,结束日期\nA,2026-01-01,2026-01-02\n".encode())["file_id"]
    result = execute_plan(file_id, make_plan([
        calculate_duration("开始日期", "结束日期"),
        aggregate(["应用"]),
    ], answers(unit="hours", cross_day="start_day")))
    assert result["rows"] == [["A", 24.0]]


@pytest.mark.parametrize("start, end", [
    ("2026-01-03T09:00:00Z", "2026-01-03T10:00:00Z"),
    ("2026-01-03T09:00:00z", "2026-01-03T10:00:00z"),
    ("2026-01-03T09:00:00+08:00", "2026-01-03T10:00:00+08:00"),
    ("2026-01-03T09:00:00-05:00", "2026-01-03T10:00:00-05:00"),
    ("2026-01-03T09:00:00Z", "2026-01-03 10:00:00"),
    ("2026-01-03 09:00:00", "2026-01-03T10:00:00+08:00"),
])
def test_offset_text_is_skipped_not_silently_parsed(start, end):
    file_id = upload_csv("offset.csv", f"应用,开始时间,结束时间\nA,{start},{end}\n".encode())["file_id"]
    result = execute_plan(file_id, make_plan([calculate_duration(), aggregate(["应用"])], CONFIRMED))
    assert result["rows"] == []
    assert result["message"] == "已跳过 1 条带时区信息的时间记录。 该查询条件下无数据。"


def test_offset_free_text_is_computed_normally():
    file_id = upload_csv(
        "normal.csv",
        "应用,开始时间,结束时间\nA,2026-01-03 09:00:00,2026-01-03 10:00:00\n".encode(),
    )["file_id"]
    result = execute_plan(file_id, make_plan([calculate_duration(), aggregate(["应用"])], CONFIRMED))
    assert result["rows"] == [["A", 60.0]]
    assert result["message"] == ""


def test_mixed_offset_input_reports_counts_and_computes_only_normal_rows(offset_file):
    result = execute_plan(offset_file, make_plan(
        [calculate_duration(), aggregate(["应用"]), sort("value", "desc")],
        answers(cross_day="start_day"),
    ))
    assert result["rows"] == [["正常B", 90.0], ["正常A", 60.0]]
    assert result["message"] == (
        "已跳过 6 条带时区信息的时间记录、2 条空值或无法解析的时间记录、"
        "1 条结束早于开始的记录。"
    )


@pytest.mark.parametrize("start,end", [
    ("2026-01-01 09:00:00 UTC", "2026-01-01 10:00:00 Asia/Shanghai"),
    ("2026-01-01 09:00:00 GMT", "2026-01-01 10:00:00"),
    ("2026-01-01 09:00:00", "2026-01-01 10:00:00 America/New_York"),
    ("2026-01-01 09:00:00 Etc/GMT+8", "2026-01-01 10:00:00"),
])
def test_named_timezone_is_skipped_and_reported(start, end):
    file_id = upload_csv("named.csv", f"应用,开始时间,结束时间\nA,{start},{end}\n".encode())["file_id"]
    result = execute_plan(file_id, make_plan([calculate_duration(), aggregate(["应用"])], CONFIRMED))
    assert result["rows"] == []
    assert result["message"] == "已跳过 1 条带时区信息的时间记录。 该查询条件下无数据。"


def test_mixed_named_timezone_and_unrecognized_input_are_not_silently_cast():
    csv = ("应用,开始时间,结束时间\n"
           "有效,2026-01-01 09:00:00,2026-01-01 10:00:00\n"
           "带时区,2026-01-01 09:00:00 UTC,2026-01-01 10:00:00\n"
           "偏移,2026-01-01T09:00:00Z,2026-01-01 10:00:00\n"
           "未知,2026-01-01 09:00:00+08:00[Asia/Shanghai],2026-01-01 10:00:00\n")
    file_id = upload_csv("mixed.csv", csv.encode())["file_id"]
    result = execute_plan(file_id, make_plan([calculate_duration(), aggregate(["应用"])], CONFIRMED))
    assert result["rows"] == [["有效", 60.0]]
    assert result["message"] == "已跳过 2 条带时区信息的时间记录、1 条空值或无法解析的时间记录。"
