"""Detail-plan and aggregate-operation tests with independent expected values."""

import pytest

from datatalk.agent_executor import execute_plan
from datatalk.data_service import upload_csv
from datatalk.errors import DataError

WEATHER = (
    "日期,城市,温度\n"
    "2026-01-01,甲,10\n"
    "2026-01-01,甲,15\n"
    "2026-01-02,甲,20\n"
    "2026-01-03,甲,20\n"
    "2026-01-04,甲,\n"
    "2026-01-05,乙,25\n"
)
STUDENTS = (
    "学号,班级,成绩\n"
    "S1,一班,60\n"
    "S1,一班,80\n"
    "S2,一班,55\n"
    "S3,二班,90\n"
    "S4,二班,60\n"
    "S5,二班,60\n"
)


def plan(*steps):
    return {"status": "ready", "steps": list(steps)}


def select(*fields):
    return {"tool": "select", "arguments": {"fields": list(fields)}}


def sort(field, direction="desc"):
    return {"tool": "sort", "arguments": {"field": field, "direction": direction}}


def limit(count):
    return {"tool": "limit", "arguments": {"count": count}}


def filter_step(field, operator, value):
    return {"tool": "filter", "arguments": {"field": field, "operator": operator, "value": value}}


def aggregate(measure, operation, group_by=(), measure_kind="other"):
    return {"tool": "aggregate", "arguments": {
        "measure": measure, "operation": operation,
        "group_by": list(group_by), "measure_kind": measure_kind,
    }}


def test_detail_select_filter_sort_limit_stable_ties():
    file_id = upload_csv("weather.csv", WEATHER.encode())["file_id"]
    result = execute_plan(file_id, plan(
        filter_step("城市", "eq", "甲"),
        select("日期", "温度"),
        sort("温度", "desc"),
        limit(3),
    ))
    assert result["columns"] == ["日期", "温度"]
    assert result["rows"] == [
        ["2026-01-02", 20],
        ["2026-01-03", 20],
        ["2026-01-01", 15],
    ]
    assert "WHERE" in result["sql"]
    assert '"温度" DESC' in result["sql"]
    assert '"日期" ASC' in result["sql"]
    assert "LIMIT 3" in result["sql"]
    assert "空值排在最后；并列时按 日期 升序，仅返回前 3 行。" in result["message"]


def test_detail_null_values_sort_last_and_ascending():
    file_id = upload_csv("weather.csv", WEATHER.encode())["file_id"]
    result = execute_plan(file_id, plan(
        select("日期", "温度"),
        sort("温度", "asc"),
        limit(6),
    ))
    assert result["rows"] == [
        ["2026-01-01", 10],
        ["2026-01-01", 15],
        ["2026-01-02", 20],
        ["2026-01-03", 20],
        ["2026-01-05", 25],
        ["2026-01-04", None],
    ]
    assert "空值排在最后；并列时按 日期 升序，仅返回前 6 行。" in result["message"]


def test_detail_top_n_tie_boundary_is_deterministic():
    file_id = upload_csv("weather.csv", WEATHER.encode())["file_id"]
    result = execute_plan(file_id, plan(
        filter_step("城市", "eq", "甲"),
        select("日期", "温度"),
        sort("温度", "desc"),
        limit(1),
    ))
    assert result["rows"] == [["2026-01-02", 20]]
    assert "仅返回前 1 行" in result["message"]


def test_detail_limit_without_sort_has_stable_default_order():
    file_id = upload_csv("weather.csv", WEATHER.encode())["file_id"]
    result = execute_plan(file_id, plan(
        select("日期", "温度"),
        limit(2),
    ))
    assert result["rows"] == [
        ["2026-01-01", 10],
        ["2026-01-01", 15],
    ]
    assert "未指定排序，按 日期、温度 升序" in result["message"]


def test_day_top_n_rejects_record_count_when_dates_duplicate():
    file_id = upload_csv("weather.csv", WEATHER.encode())["file_id"]
    candidate = plan(
        select("日期", "温度"),
        sort("温度", "desc"),
        limit(2),
    )
    with pytest.raises(DataError) as err:
        execute_plan(file_id, candidate, question="温度最高的2天")
    assert err.value.code == "NOT_ANALYZABLE"
    assert "同一天多条记录" in err.value.message
    assert "无法把前 N 条记录当作前 N 天" in err.value.message

    records = execute_plan(file_id, candidate, question="温度最高的前2条记录")
    assert records["rows"] == [["2026-01-05", 25], ["2026-01-02", 20]]


def test_day_top_n_is_allowed_when_each_date_has_one_record():
    file_id = upload_csv(
        "daily.csv",
        "日期,温度\n2026-01-01,10\n2026-01-02,20\n2026-01-03,30\n".encode(),
    )["file_id"]
    result = execute_plan(file_id, plan(
        select("日期", "温度"),
        sort("温度", "desc"),
        limit(2),
    ), question="温度最高的2天")
    assert result["rows"] == [["2026-01-03", 30], ["2026-01-02", 20]]
    assert "每个日期仅一行" in result["message"]


def test_aggregate_max_min_by_date_and_null_last():
    file_id = upload_csv("weather.csv", WEATHER.encode())["file_id"]
    maximum = execute_plan(file_id, plan(
        aggregate("温度", "max", ["日期"]),
        sort("value", "desc"),
        limit(10),
    ))
    assert maximum["rows"] == [
        ["2026-01-05", 25],
        ["2026-01-02", 20],
        ["2026-01-03", 20],
        ["2026-01-01", 15],
        ["2026-01-04", None],
    ]
    minimum = execute_plan(file_id, plan(
        aggregate("温度", "min", ["日期"]),
        sort("value", "asc"),
        limit(10),
    ))
    assert minimum["rows"] == [
        ["2026-01-01", 10],
        ["2026-01-02", 20],
        ["2026-01-03", 20],
        ["2026-01-05", 25],
        ["2026-01-04", None],
    ]
    assert "空值排在最后；并列时按 日期 升序，仅返回前 10 行。" in maximum["message"]


def test_count_and_distinct_count_differ_on_duplicates():
    file_id = upload_csv("students.csv", STUDENTS.encode())["file_id"]
    common = [
        filter_step("成绩", "gte", 60),
    ]
    count_scores = execute_plan(file_id, plan(
        *common, aggregate("成绩", "count"),
    ))
    distinct_scores = execute_plan(file_id, plan(
        *common, aggregate("成绩", "distinct_count"),
    ))
    distinct_students = execute_plan(file_id, plan(
        *common, aggregate("学号", "distinct_count"),
    ))
    by_class = execute_plan(file_id, plan(
        *common,
        aggregate("学号", "distinct_count", ["班级"]),
        sort("value", "desc"),
    ))
    assert count_scores["rows"] == [[5]]
    assert distinct_scores["rows"] == [[3]]
    assert distinct_students["rows"] == [[4]]
    assert by_class["rows"] == [["二班", 3], ["一班", 1]]


def test_count_and_distinct_count_ignore_nulls():
    file_id = upload_csv(
        "nulls.csv",
        "学号,成绩\nS1,60\nS2,\nS3,60\nS3,60\n".encode(),
    )["file_id"]
    assert execute_plan(file_id, plan(aggregate("成绩", "count")))["rows"] == [[3]]
    assert execute_plan(file_id, plan(aggregate("成绩", "distinct_count")))["rows"] == [[1]]
    assert execute_plan(file_id, plan(aggregate("学号", "count")))["rows"] == [[4]]
    assert execute_plan(file_id, plan(aggregate("学号", "distinct_count")))["rows"] == [[3]]


def test_max_min_reject_text_fields():
    file_id = upload_csv("students.csv", STUDENTS.encode())["file_id"]
    with pytest.raises(DataError) as err:
        execute_plan(file_id, plan(aggregate("学号", "max")))
    assert err.value.code == "INVALID_ARGUMENT"
    assert "最大值/最小值需要数值或日期字段" in err.value.message
    with pytest.raises(DataError) as err:
        execute_plan(file_id, plan(aggregate("学号", "min")))
    assert err.value.code == "INVALID_ARGUMENT"
    with pytest.raises(DataError) as err:
        execute_plan(file_id, plan(aggregate("学号", "sum")))
    assert err.value.code == "INVALID_ARGUMENT"
    assert "求和或均值需要数值字段" in err.value.message


def test_distinct_count_on_duration_column_does_not_need_units():
    file_id = upload_csv(
        "durations.csv",
        "应用,使用时长\n浏览器,120\n浏览器,60\n编辑器,120\n".encode(),
    )["file_id"]
    result = execute_plan(file_id, plan(
        aggregate("使用时长", "distinct_count", measure_kind="duration"),
    ))
    assert result["rows"] == [[2]]
    assert "unit" not in result
