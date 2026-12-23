"""Independent arithmetic and session-level checks for structured analysis."""

import csv
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook
import pytest

from datatalk import data_service, database, history
from datatalk.analysis import _month_bounds
from datatalk.app import app

DATA = Path(__file__).resolve().parents[1] / "data"
SAMPLE = (DATA / "sample_sales.csv").read_bytes()
DONE = {"field": "订单状态", "operator": "eq", "value": "已完成"}
METRIC = {"operation": "sum", "measure": "订单金额", "filters": [DONE]}
MONTH = {**METRIC, "date_field": "订单日期", "month": "2026-02", "comparison": "mom"}


@pytest.fixture
def client():
    with TestClient(app) as client:
        yield client


def upload(client, content, name="demo.csv", **params):
    response = client.post("/api/files", files={"file": (name, content)}, params=params)
    assert response.status_code == 200, response.text
    return response.json()["file_id"]


def session(client, content=SAMPLE, name="demo.csv", **params):
    fid = upload(client, content, name, **params)
    sid = client.post("/api/sessions", json={"file_id": fid}).json()["session_id"]
    return sid, fid


def post(client, source, action, body=None, status=200):
    sid, fid = source
    response = client.post(f"/api/sessions/{sid}/analysis/{action}",
                           json={"file_id": fid, **(body or {})})
    assert response.status_code == status, response.text
    result = response.json()
    if status == 200:
        assert (result["session_id"], result["file_id"]) == source
        assert result["status"] == "success" and result["sql_statements"]
        assert all(sql.startswith("SELECT ") for sql in result["sql_statements"])
    return result


def test_overview_duplicates_nulls_and_histogram(client):
    data = '组,值,常数,空列,日期\nA,-0.5,7,,2024-02-29\nA,-0.5,7,,2024-02-29\nB,0,7,,\nC,0.5,7,,\n, ,7,,\n'
    result = post(client, session(client, data.encode()), "overview")
    assert (result["row_count"], result["duplicate_count"], result["duplicate_rate"]) == (5, 1, 0.2)
    group, number, constant, empty, day = result["fields"]
    assert group["distinct_count"] == 3 and group["missing_count"] == 1
    assert number["missing_rate"] == 0.2 and number["non_null_count"] == 4
    assert (number["min"], number["max"], number["sum"], number["mean"]) == (-0.5, 0.5, -0.5, -0.125)
    assert [item["count"] for item in number["histogram"]] == [2, 0, 0, 0, 0, 1, 0, 0, 0, 1]
    assert constant["histogram"] == [{"lower": 7, "upper": 7, "count": 5}]
    assert empty["missing_rate"] == 1 and empty["distinct_count"] == 0
    assert day["min"] == day["max"] == "2024-02-29"


def test_drilldown_month_category_region_and_back(client):
    source = session(client)
    parent = {**METRIC, "group_by": ["订单日期"], "month_field": "订单日期"}
    months = post(client, source, "drilldown", parent)
    assert months["rows"] == [
        ["2026-01-01", 248],
        ["2026-02-01", 540],
        ["2026-03-01", 504],
        ["2026-04-01", 140],
    ]
    child = {**METRIC, "group_by": ["商品类别"], "filters": [
        DONE, {"field": "订单日期", "operator": "month", "value": "2026-02"}]}
    categories = post(client, source, "drilldown", child)
    assert categories["rows"] == [["食品", 320], ["家居", 120], ["文具", 100]]
    assert categories["columns"] == ["商品类别", "value"]
    assert categories["scope"]["filters"] == child["filters"]
    assert categories["sql"] == categories["sql_statements"][0]
    next_step = {**child, "group_by": ["销售地区", "商品名称"], "filters": [
        *child["filters"], {"field": "商品类别", "operator": "eq", "value": "食品"}]}
    assert post(client, source, "drilldown", next_step)["rows"] == [["华南", "咖啡豆", 320]]
    assert post(client, source, "drilldown", parent) == months


@pytest.mark.parametrize(("offset", "expected"), [
    (-1, ("2024-02-01", "2024-02-29")), (-12, ("2023-03-01", "2023-03-31"))
])
def test_month_bounds(offset, expected):
    assert _month_bounds("2024-03", offset) == expected


def test_mom_comparison_and_reconciliation(client):
    source = session(client)
    total = post(client, source, "comparison", MONTH)
    assert total["baseline"] == {"start": "2026-01-01", "end": "2026-01-31",
                                 "row_count": 2, "missing_count": 0, "value": 248}
    assert total["current"]["value"] == 540 and total["change"] == 292
    assert total["change_rate"] == pytest.approx(292 / 248)
    split = post(client, source, "contribution", {**MONTH, "dimension": "商品类别"})
    assert [r[:4] for r in split["rows"]] == [
        ["食品", 160, 320, 160], ["文具", None, 100, 100], ["家居", 88, 120, 32]]
    assert sum(r[3] for r in split["rows"]) == total["change"]
    assert sum(r[4] for r in split["rows"]) == pytest.approx(1)
    assert split["warnings"]


def test_year_over_year_and_zero_net(client):
    source = session(client, "日,组,金额\n2024-02-29,A,10\n2024-02-01,,20\n2025-01-31,B,99\n"
                     "2025-02-28,B,25\n2025-02-01,,5\n,A,3\n".encode())
    body = {"operation": "sum", "measure": "金额", "date_field": "日", "month": "2025-02",
            "comparison": "yoy", "dimension": "组"}
    result = post(client, source, "contribution", body)
    assert result["change"] == result["change_rate"] == 0
    assert result["rows"] == [["B", None, 25, 25, None], [None, 20, 5, -15, None],
                              ["A", 10, None, -10, None]]
    assert any("日期为空" in s for s in result["warnings"])


def test_missing_period_zero_and_missing_measures(client):
    source = session(client, "日,组,金额\n2025-12-31,A,0\n2026-01-01,A,1.25\n2026-01-02,B,\n"
                     "2026-02-01,A,\n".encode())
    body = {"operation": "sum", "measure": "金额", "date_field": "日",
            "month": "2026-01", "comparison": "mom"}
    result = post(client, source, "comparison", body)
    assert result["baseline"]["start"] == "2025-12-01"
    assert result["change"] == 1.25 and result["change_rate"] is None
    assert result["current"]["missing_count"] == 1 and len(result["warnings"]) == 2
    error = post(client, source, "contribution", {**body, "dimension": "组"}, 400)
    assert error["code"] == "NOT_ANALYZABLE"
    empty = post(client, source, "comparison", {**body, "month": "2026-02"})
    assert empty["current"]["value"] is None and empty["change"] is None
    missing = post(client, source, "contribution", {**body, "dimension": "组", "operation": "count",
                                                   "comparison": "yoy"})
    assert missing["rows"] == [] and missing["baseline"]["value"] is None
    assert missing["current"]["value"] == 1 and missing["change"] is None


def test_count_all_and_non_null_by_category(client):
    source = session(client, "日,组,金额\n2026-01-01,A,7\n2026-02-01,B,1\n2026-02-02,B,\n".encode())
    body = {"date_field": "日", "operation": "count", "comparison": "mom",
            "month": "2026-02", "dimension": "组"}
    result = post(client, source, "contribution", body)
    assert result["rows"] == [["B", None, 2, 2, 2], ["A", 1, None, -1, -1]]
    result = post(client, source, "contribution", {**body, "measure": "金额"})
    assert result["change"] == 0 and result["current"]["missing_count"] == 1


def test_quoted_field_and_filter_value_are_data(client):
    source = session(client, '"名""称",数字\nO\'Brien,6\n甲,9\n'.encode())
    body = {"operation": "count", "group_by": ['名"称'],
            "filters": [{"field": '名"称', "operator": "eq", "value": "O'Brien"}]}
    assert post(client, source, "drilldown", body)["rows"] == [["O'Brien", 1]]
    body["filters"][0]["value"] = "甲' OR '1'='1"
    empty = post(client, source, "drilldown", body)
    assert empty["rows"] == [] and "无数据" in empty["message"]


@pytest.mark.parametrize(("overrides", "status"), [
    ({"measure": "订单状态"}, 400), ({"measure": None}, 400), ({"operation": "raw"}, 422),
    ({"group_by": ["商品类别", "商品类别"]}, 400), ({"group_by": ["不存在"]}, 400),
    ({"group_by": ["商品类别"], "month_field": "商品类别"}, 400),
    ({"filters": [{"field": "订单日期", "operator": "eq", "value": "2025-02-29"}]}, 400),
    ({"filters": [{"field": "订单金额", "operator": "eq", "value": "1 OR 1=1"}]}, 400),
    ({"filters": [{"field": "订单金额", "operator": "eq", "value": True}]}, 422),
    ({"filters": [{"field": "订单金额", "operator": "is_null", "value": 0}]}, 400),
    ({"filters": [{"field": "商品类别", "operator": "contains", "value": "食"}]}, 422),
    ({"filters": [DONE] * 13}, 422), ({"sql": "SELECT 1"}, 422),
])
def test_reject_invalid_arguments_before_query(client, overrides, status, monkeypatch):
    source = session(client)
    monkeypatch.setattr(data_service, "query", lambda *a, **kw: pytest.fail("unexpected query"))
    post(client, source, "drilldown", {**METRIC, "group_by": ["商品类别"], **overrides}, status)


@pytest.mark.parametrize(("overrides", "status"), [
    ({"month": "2026-13"}, 422), ({"month": "0001-01"}, 400),
    ({"date_field": "商品名称"}, 400), ({"comparison": "wrong"}, 422),
    ({"filters": [{"field": "订单日期", "operator": "gt", "value": "2026-01-01"}]}, 400),
    ({"operation": "avg"}, 422), ({"dimension": "未知列"}, 400),
])
def test_reject_incompatible_contribution(client, overrides, status):
    post(client, session(client), "contribution", {**MONTH, "dimension": "商品类别", **overrides}, status)


def test_student_and_time_data(client):
    source = session(client, (DATA / "sample_student_scores.csv").read_bytes())
    body = {"operation": "avg", "measure": "成绩", "group_by": ["班级"],
            "filters": [{"field": "考试", "operator": "eq", "value": "期中"},
                        {"field": "科目", "operator": "eq", "value": "数学"}]}
    assert post(client, source, "drilldown", body)["rows"] == [["一班", 85], ["二班", 75]]
    source = session(client, (DATA / "time_stats_duration.csv").read_bytes())
    body = {"operation": "sum", "measure": "使用时长", "group_by": ["应用"],
            "filters": [{"field": "应用", "operator": "ne", "value": "空闲"},
                        {"field": "日期", "operator": "lte", "value": "2026-01-02"},
                        {"field": "使用时长", "operator": "gte", "value": 45}]}
    assert post(client, source, "drilldown", body)["rows"] == [["编辑器", 180], ["浏览器", 90], ["通讯", 45]]


def test_session_excel_and_integrity(client):
    sid, primary = session(client)
    workbook = Workbook()
    workbook.active.append(["无关"])
    workbook.active.append([999])
    sheet = workbook.create_sheet("成绩")
    sheet.append(["分数", "日期"])
    sheet.append([80, date(2026, 1, 1)])
    buffer = BytesIO()
    workbook.save(buffer)
    fid = upload(client, buffer.getvalue(), "demo.xlsx", sheet="成绩")
    post(client, (sid, fid), "overview", status=409)
    assert client.post(f"/api/sessions/{sid}/files", json={"file_id": fid}).status_code == 200
    history.reset_store()
    active = upload(client, b"active\n1\n")
    result = post(client, (sid, fid), "overview")
    assert result["sheet"] == "成绩" and result["fields"][0]["sum"] == 80
    assert data_service.get_schema(active).columns[0].name == "active"
    assert client.delete(f"/api/sessions/{sid}/files/{fid}").status_code == 200
    post(client, (sid, fid), "overview", status=409)
    post(client, ("missing", primary), "overview", status=404)
    path = history.get_store().files_dir / f"{primary}.csv"
    path.write_bytes(SAMPLE.replace(b"160", b"161"))
    post(client, (sid, primary), "overview", status=409)
    path.unlink()
    post(client, (sid, primary), "overview", status=404)


def test_volume_policy_and_recovery(client, monkeypatch):
    source = session(client, (DATA / "sales_volume_5000.csv").read_bytes())
    result = post(client, source, "overview")
    assert result["row_count"] == 5000
    amount = next(f for f in result["fields"] if f["name"] == "订单金额")
    assert amount["sum"] == 1281139.5 and sum(b["count"] for b in amount["histogram"]) == 5000
    with (DATA / "sales_volume_5000.csv").open(encoding="utf-8-sig", newline="") as handle:
        values = [Decimal(row["订单金额"]) for row in csv.DictReader(handle)]
    low, high = min(values), max(values)
    counts = [0] * 10
    for value in values:
        counts[min(9, int((value - low) * 10 / (high - low)))] += 1
    assert [b["count"] for b in amount["histogram"]] == counts
    body = {**METRIC, "group_by": ["订单编号"]}
    assert post(client, source, "drilldown", body, 400)["code"] == "RESOURCE_EXCEEDED"
    with monkeypatch.context() as m:
        m.setattr(database, "TIMEOUT_SECONDS", 0)
        assert post(client, source, "overview", status=408)["code"] == "TIMEOUT"
    with monkeypatch.context() as m:
        m.setattr(database, "MAX_RESULT_BYTES", 500)
        assert post(client, source, "overview", status=400)["code"] == "RESOURCE_EXCEEDED"
    result = post(client, source, "drilldown", {**METRIC, "group_by": ["商品类别"]})
    assert result["row_count"] == 4003
    assert sum(row[1] for row in result["rows"]) == pytest.approx(1036032.8)


def test_precision_and_negative_change(client):
    large = "123456789012345678901234567890123456"
    source = session(client, f"日,组,金额\n2026-01-01,A,{large}.02\n2026-02-01,A,{large}.01\n".encode())
    body = {"date_field": "日", "operation": "sum", "measure": "金额", "comparison": "mom",
            "month": "2026-02", "dimension": "组"}
    result = post(client, source, "contribution", body)
    assert result["change"] == -0.01 and result["change_rate"] < 0
    assert result["rows"] == [["A", large + ".02", large + ".01", -0.01, 1]]
    amounts = post(client, source, "overview")["fields"][2]
    assert [b["count"] for b in amounts["histogram"]] == [1] + [0] * 8 + [1]


def test_analysis_shares_deadline_and_always_checks_sql(client, monkeypatch):
    source = session(client)
    checked = []
    validate = database.PolicyWarden.validate_sql

    def record(sql):
        checked.append(sql)
        return validate(sql)

    monkeypatch.setattr(database.PolicyWarden, "validate_sql", record)
    result = post(client, source, "overview")
    assert len(checked) == len(result["sql_statements"]) > 1
    start = database.monotonic()
    monkeypatch.setattr(database, "monotonic", lambda: start + 100)
    assert post(client, source, "overview", status=408)["code"] == "TIMEOUT"


def test_null_drilldown_and_filtered_dates(client):
    data = "日,组,指标\n2024-01-01,,\n2024-01-02,,2\n2024-01-03,C,1\n"
    source = session(client, data.encode())
    body = {"group_by": ["组"], "operation": "min", "measure": "指标",
            "filters": [{"field": "组", "operator": "is_null"}]}
    result = post(client, source, "drilldown", body)
    assert result["rows"] == [[None, 2]] and result["missing_count"] == 1
    assert result["warnings"]
    body["filters"].append({"field": "指标", "operator": "not_null"})
    assert post(client, source, "drilldown", body)["row_count"] == 1


def test_openapi_discovery(client):
    paths = client.get("/openapi.json").json()["paths"]
    for action in ("overview", "drilldown", "comparison", "contribution"):
        operation = paths["/api/sessions/{session_id}/analysis/" + action]["post"]
        assert operation["requestBody"]["required"]
        schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
        assert schema["$ref"].endswith(action.capitalize() + "Result")
