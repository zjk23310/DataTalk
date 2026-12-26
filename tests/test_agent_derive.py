from unittest.mock import patch

import pytest

from datatalk.agent_executor import execute_plan
from datatalk.agent_planner import plan_analysis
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
