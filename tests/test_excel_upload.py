"""Excel upload, sheet persistence and comparison through the real HTTP session flow."""

from datetime import date
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from datatalk import data_service, history
from datatalk.app import app

DATA_DIR = Path(__file__).resolve().parents[1] / "data"

SUMMARY_PLAN = {
    "status": "ready",
    "steps": [
        {"tool": "aggregate", "arguments": {
            "measure": "订单金额", "operation": "sum",
            "group_by": ["商品类别"], "measure_kind": "other",
        }},
        {"tool": "sort", "arguments": {"field": "value", "direction": "desc"}},
    ],
}


@pytest.fixture
def client():
    with TestClient(app) as client:
        yield client


def workbook_bytes() -> bytes:
    workbook = Workbook()
    hidden = workbook.active
    hidden.title = "Hidden"
    hidden.append(["商品类别", "订单金额"])
    hidden.append(["隐藏", 999])
    hidden.sheet_state = "hidden"

    data = workbook.create_sheet("Data")
    data.append(["订单日期", "商品类别", "订单金额", "订单编号", "备注"])
    data.append([date(2026, 1, 15), "食品", 10, "001", "a"])
    data.append([date(2026, 2, 15), "家居", 20.5, "002", ""])
    data.append([None, None, None, None, None])
    data.append([date(2026, 3, 15), "食品", 30, "003", "b"])
    for row in (2, 3, 5):
        data.cell(row=row, column=1).number_format = "yyyy-mm-dd"

    summary = workbook.create_sheet("Summary")
    summary.append(["商品类别", "订单金额"])
    summary.append(["食品", 100])
    summary.append(["家居", 200])

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def upload(client, name="sales.xlsx", content=None, sheet=None):
    content = workbook_bytes() if content is None else content
    url = "/api/files" + (f"?sheet={sheet}" if sheet else "")
    return client.post(url, files={"file": (name, content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})


def assert_invalid(response, reason=""):
    assert response.status_code == 400, response.text
    data = response.json()
    assert data["status"] == "error"
    assert data["code"] == "INVALID_ARGUMENT"
    assert reason in data["message"]


def simulate_restart():
    if data_service._current is not None:
        data_service._current.db.close()
    data_service._current = None
    history.reset_store()


def test_sheet_inspection_lists_visible_sheets_without_persisting(client):
    content = (DATA_DIR / "sample_sales_sheets.xlsx").read_bytes()
    mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    response = client.post("/api/files/sheets", files={"file": ("sample_sales_sheets.xlsx", content, mime)})
    assert response.status_code == 200, response.text
    assert response.json() == {
        "format": "xlsx",
        "sheets": ["订单明细", "类别汇总", "地区汇总"],
        "default_sheet": "订单明细",
    }
    # 只读列出工作表：不创建文件 ID、不写入历史会话
    assert "file_id" not in response.json()
    assert client.get("/api/sessions").json()["sessions"] == []

    corrupt = client.post("/api/files/sheets", files={"file": ("bad.xlsx", b"not an xlsx", mime)})
    assert_invalid(corrupt, "无法读取 .xlsx")
    csv = client.post("/api/files/sheets", files={"file": ("sales.csv", b"a\n1", "text/csv")})
    assert_invalid(csv, ".xlsx")


def test_sample_multi_sheet_workbook_fixture_supports_sheet_selection(client):
    content = (DATA_DIR / "sample_sales_sheets.xlsx").read_bytes()

    default = upload(client, name="sample_sales_sheets.xlsx", content=content)
    assert default.status_code == 200, default.text
    first = default.json()
    assert first["format"] == "xlsx"
    assert first["sheet"] == "订单明细"
    assert first["sheets"] == ["订单明细", "类别汇总", "地区汇总"]
    assert first["row_count"] == 12
    assert [column["name"] for column in first["columns"]] == [
        "订单编号", "订单日期", "商品名称", "商品类别",
        "销售地区", "销售数量", "订单金额", "订单状态",
    ]
    assert first["columns"][1]["type"] == "date"
    assert first["columns"][6]["type"] == "number"

    summary = upload(client, name="sample_sales_sheets.xlsx", content=content, sheet="类别汇总")
    assert summary.status_code == 200, summary.text
    summary_data = summary.json()
    assert summary_data["sheet"] == "类别汇总"
    assert summary_data["sheets"] == ["订单明细", "类别汇总", "地区汇总"]
    assert summary_data["row_count"] == 3
    assert [column["name"] for column in summary_data["columns"]] == [
        "商品类别", "订单笔数", "订单金额合计", "已完成订单金额",
    ]

    region = upload(client, name="sample_sales_sheets.xlsx", content=content, sheet="地区汇总")
    assert region.status_code == 200, region.text
    assert region.json()["sheet"] == "地区汇总"
    assert region.json()["row_count"] == 3

    hidden = upload(client, name="sample_sales_sheets.xlsx", content=content, sheet="隐藏说明")
    assert_invalid(hidden, "不存在或不可见")


def test_xlsx_reads_first_visible_sheet_and_preserves_schema(client):
    content = workbook_bytes()
    response = upload(client, content=content)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["format"] == "xlsx"
    assert data["sheet"] == "Data"
    assert data["sheets"] == ["Data", "Summary"]
    assert data["row_count"] == 3
    assert data["size_bytes"] == len(content)
    assert data["warnings"] == []
    assert data["columns"] == [
        {"name": "订单日期", "type": "date"},
        {"name": "商品类别", "type": "string"},
        {"name": "订单金额", "type": "number"},
        {"name": "订单编号", "type": "string"},
        {"name": "备注", "type": "string"},
    ]


def test_xlsx_selects_a_visible_sheet_and_rejects_bad_files(client):
    content = workbook_bytes()
    selected = upload(client, sheet="Summary", content=content)
    assert selected.status_code == 200, selected.text
    data = selected.json()
    assert data["sheet"] == "Summary"
    assert data["row_count"] == 2
    assert [column["name"] for column in data["columns"]] == ["商品类别", "订单金额"]

    assert_invalid(upload(client, sheet="Hidden", content=content), "不存在或不可见")
    assert_invalid(upload(client, sheet="Missing", content=content), "不存在或不可见")
    assert_invalid(upload(client, name="sales.xls", content=content), "仅支持 .csv 或 .xlsx")
    assert_invalid(upload(client, name="sales.xlsx", content=b"not an xlsx file"), "无法读取 .xlsx")

    empty = Workbook()
    empty_buffer = BytesIO()
    empty.save(empty_buffer)
    assert_invalid(upload(client, name="empty.xlsx", content=empty_buffer.getvalue()), "Excel 工作表为空")


def test_xlsx_sheet_survives_restart_and_drives_analysis(client):
    uploaded = upload(client, sheet="Summary").json()
    session = client.post("/api/sessions", json={"file_id": uploaded["file_id"]})
    assert session.status_code == 200, session.text
    session_id = session.json()["session_id"]

    simulate_restart()
    with patch("datatalk.agent_planner._request", return_value=SUMMARY_PLAN):
        response = client.post(
            f"/api/sessions/{session_id}/questions",
            json={"question": "各商品类别的订单金额合计是多少？"},
        )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "success"
    assert data["rows"] == [["家居", 200], ["食品", 100]]

    detail = client.get(f"/api/sessions/{session_id}").json()
    assert detail["file"]["format"] == "xlsx"
    assert detail["file"]["sheet"] == "Summary"
    assert detail["file"]["sheets"] == ["Data", "Summary"]


def test_two_xlsx_tables_compare_through_the_session(client):
    first = upload(client, name="first.xlsx", sheet="Summary").json()
    second = upload(client, name="second.xlsx", sheet="Summary").json()
    session = client.post("/api/sessions", json={"file_id": first["file_id"]}).json()
    session_id = session["session_id"]
    assert client.post(
        f"/api/sessions/{session_id}/files", json={"file_id": second["file_id"]},
    ).status_code == 200

    with patch("datatalk.agent_planner._request") as model:
        clarification = client.post(
            f"/api/sessions/{session_id}/questions", json={"question": "比较两份数据表"},
        ).json()
        assert clarification["status"] == "clarification_required"
        assert "sum_0" in clarification["options"]
        simulate_restart()
        result = client.post(f"/api/sessions/{session_id}/questions", json={
            "clarification_id": clarification["clarification_id"], "choice": "count",
        })
        assert result.status_code == 200, result.text
        data = result.json()
        assert data["status"] == "success"
        assert data["rows"] == [["第1份：first.xlsx", 2], ["第2份：second.xlsx", 2]]
        model.assert_not_called()
