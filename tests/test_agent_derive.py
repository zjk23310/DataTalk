from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from datatalk.agent_executor import execute_plan
from datatalk.agent_planner import plan_analysis
from datatalk.app import app
from datatalk.data_service import get_schema, upload_csv
from datatalk.errors import DataError


def step(tool, **args):
    return {"tool": tool, "arguments": args}


def plan(*steps):
    return {"status": "ready", "steps": list(steps), "confirmed": {"derive": "confirm"}}


def calc(op="multiply", **changes):
    return step("derive", **{"name": "amount", "operator": op, "left": "qty", "right": "price", **changes})


@pytest.fixture
def items():
    return upload_csv("sales.csv", b"city,qty,price\nA,2,1.25\nB,5,2\nA,-1,2\nC,5,0\nD,,6\n")["file_id"]


@pytest.mark.parametrize("op,expected", [
    ("multiply", [2.5, -2, 10, 0, None]), ("divide", [1.6, -0.5, 2.5, None, None]),
    ("add", [3.25, 1, 7, 5, None]), ("subtract", [0.75, -3, 3, 5, None]),
])
def test_arithmetic_detail(items, op, expected):
    result = execute_plan(items, plan(calc(op), step("select", fields=["city", "amount"]),
                                      step("sort", field="city", direction="asc")))
    assert sorted((r[1] for r in result["rows"] if r[1] is not None)) == sorted(v for v in expected if v is not None)
    assert len(result["rows"]) == 5
    assert "amount" not in [c.name for c in get_schema(items).columns]


def test_confirm_filtered_product_ranking(items):
    candidate = plan(step("filter", field="qty", operator="gt", value=0), calc(),
                     step("aggregate", measure="amount", operation="sum", group_by=["city"], measure_kind="other"),
                     step("sort", field="value", direction="desc"), step("limit", count=2))
    candidate.pop("confirmed")
    kwargs = dict(question="qty 大于 0 时金额前两名", schema=get_schema(items), endpoint="", model="", api_key="")
    with patch("datatalk.agent_planner._request", return_value=candidate) as model:
        first = plan_analysis(**kwargs)
        assert "qty * price" in first["question"] and "0" in first["question"]
        ready = plan_analysis(**kwargs, pending_plan=first["pending_plan"], confirmed={"derive": "confirm"})
        assert model.call_count == 1
    assert execute_plan(items, ready)["rows"] == [["B", 10], ["A", 2.5]]


@pytest.mark.parametrize("invalid", [
    calc("eval"), calc(left="city"), calc(right="missing"), calc(name="QTY"),
    calc(name="value"), calc(sql="SELECT 1"), calc(name="x;"), calc(right="qty"),
])
def test_invalid_derive(items, invalid):
    with pytest.raises(DataError):
        execute_plan(items, plan(invalid, step("select", fields=["amount"])))


def test_reject_unconfirmed_and_unused(items):
    with pytest.raises(DataError, match="确认"):
        execute_plan(items, {**plan(calc(), step("select", fields=["amount"])), "confirmed": {}})
    with pytest.raises(DataError, match="临时列"):
        execute_plan(items, plan(calc(), step("select", fields=["qty"])))


@pytest.mark.parametrize("op,expected", [
    ("year", [2024, 2025]), ("month", ["2024-12", "2025-01"]), ("weekday", [7, 1]),
    ("weekday_type", ["周末", "周一至周五"]), ("hour", [23, 0]),
])
def test_local_calendar(op, expected):
    fid = upload_csv("dates.csv", b"stamp,n\n2024-12-29 23:59:59,1\n2025-01-06 00:00:00,2\n")["file_id"]
    result = execute_plan(fid, plan(step("derive", name="part", field="stamp", operator=op),
                                    step("select", fields=["n", "part"]), step("sort", field="n", direction="asc")))
    assert result["rows"] == [[1, expected[0]], [2, expected[1]]]


@pytest.mark.parametrize("bad", ["2024-01-02", "2024-02-30 04:45", "2024-02-01 04:45Z", ""])
def test_hour_requires_valid_local_clock(bad):
    fid = upload_csv("dates.csv", f"stamp,n\n2024-02-01 05:00,1\n{bad},2\n".encode())["file_id"]
    with pytest.raises(DataError, match="1 条"):
        execute_plan(fid, plan(step("derive", name="part", field="stamp", operator="hour"),
                               step("select", fields=["n", "part"])))


@pytest.mark.parametrize("cross,overlap,expected", [
    ("split", "union", {"周一至周五": 30, "周末": 60}),
    ("split", "separate", {"周一至周五": 30, "周末": 75}),
    ("start_day", "separate", {"周一至周五": 60, "周末": 45}),
])
def test_calendar_after_duration(cross, overlap, expected):
    fid = upload_csv("time.csv", (b"start,end\n2025-01-03 23:30,2025-01-04 00:30\n"
                                  b"2025-01-04 00:15,2025-01-04 01:00\n"))["file_id"]
    p = plan(step("calculate_duration", start="start", end="end"),
             step("derive", name="part", field="duration_date", operator="weekday_type"),
             step("aggregate", measure="duration_seconds", operation="sum", group_by=["part"], measure_kind="duration"))
    p["confirmed"].update(timezone="Asia/Shanghai", cross_day=cross, overlap=overlap, unit="minutes")
    assert dict(execute_plan(fid, p)["rows"]) == expected


def test_ordered_monthly_session_uses_calendar_plan_across_years():
    proposal = plan(step("derive", name="年月", field="日期", operator="month"),
                    step("aggregate", measure="金额", operation="sum", group_by=["年月"], measure_kind="other"),
                    step("sort", field="年月", direction="asc"))
    proposal.pop("confirmed")
    data = "日期,金额\n2025-01-06,10\n2025-01-07,5\n2024-01-01,4\n".encode()
    with TestClient(app) as client, patch("datatalk.agent_planner._request", return_value=proposal):
        fid = client.post("/api/files", files={"file": ("items.csv", data)}).json()["file_id"]
        sid = client.post("/api/sessions", json={"file_id": fid}).json()["session_id"]
        url = f"/api/sessions/{sid}/questions"
        first = client.post(url, json={"question": "按月份汇总金额，按年月升序排列。"}).json()
        assert first["id"] == "derive"
        result = client.post(url, json={"clarification_id": first["clarification_id"], "choice": "confirm"}).json()
        assert result["rows"] == [["2024-01", 4], ["2025-01", 15]]
