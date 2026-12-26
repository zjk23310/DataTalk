"""Real DuckDB queries with synthetic rows and fixed model proposals."""
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from datatalk import history
from datatalk.agent_executor import execute_plan
from datatalk.app import app
from datatalk.data_service import upload_csv
from datatalk.errors import DataError


RETAIL = (b"Country,CustomerID,StockCode,Description,Quantity,UnitPrice\n"
          b"GB,1,a,Pen,2,1.25\nGB,1,b,Pen,3,2.50\nFR,,b,Pen,-1,2.50\n"
          b"FR,,b,Pen,0,5.00\nDE,,b,Pen,,7.00\nGB,2,b,Pen,1,\n")


def product(**changes):
    return {"tool": "sum_product", "arguments": {
        "left": "Quantity", "right": "UnitPrice", "group_by": [], **changes,
    }}


def multi(*metrics):
    return {"tool": "multi_aggregate", "arguments": {
        "metrics": [{"measure": field, "operation": op} for field, op in metrics],
    }}


DISTINCT = multi(*[(field, "distinct_count") for field in ("Country", "CustomerID", "StockCode")])
GB = {"tool": "filter", "arguments": {"field": "Country", "operator": "eq", "value": "GB"}}


def ready(*steps):
    return {"status": "ready", "steps": list(steps)}


@pytest.mark.parametrize("question,step,expected,labels", [
    ("所有订单的总销售额是多少？", product(), [7.5], ["Quantity × UnitPrice 合计"]),
    ("一共有多少个不同国家、客户和商品？", DISTINCT, [3, 2, 2],
     ["Country 非空去重数", "CustomerID 非空去重数", "StockCode 非空去重数"]),
])
def test_session_confirms_then_restores_summary(question, step, expected, labels):
    with TestClient(app) as client, patch("datatalk.agent_planner._request", return_value=ready(step)) as model:
        fid = client.post("/api/files", files={"file": ("items.csv", RETAIL)}).json()["file_id"]
        sid = client.post("/api/sessions", json={"file_id": fid}).json()["session_id"]
        path = f"/api/sessions/{sid}"
        with patch("datatalk.agent_executor.execute_query") as query:
            first = client.post(path + "/questions", json={"question": question}).json()
            assert first["status"] == "clarification_required"
            assert all(label in first["question"] for label in labels)
            assert "全部记录" in first["question"]
            query.assert_not_called()
        history.reset_store()
        answer = {"clarification_id": first["clarification_id"], "choice": "confirm"}
        result = client.post(path + "/questions", json=answer).json()
        assert result["columns"] == labels
        assert result["rows"] == [expected]
        assert result["context"]["intent"] == "aggregate"
        assert result["sql"].startswith("SELECT")
        assert result["clarifications"] == {step["tool"]: "confirm"}
        assert model.call_count == 1
        saved = client.get(path).json()["messages"][0]["result"]
        assert saved["rows"] == [expected] and saved["sql"] == result["sql"]
        replay = client.post(path + "/questions", json={"question": "回到第一次查询的统计口径。"}).json()
        assert replay["rows"] == [expected] and model.call_count == 1


def test_temporary_agent_cancel_filtered_product_does_not_execute():
    with TestClient(app) as client, patch("datatalk.agent_planner._request", return_value=ready(GB, product())):
        fid = client.post("/api/files", files={"file": ("items.csv", RETAIL)}).json()["file_id"]
        path = "/api/agent/questions"
        first = client.post(path, json={"file_id": fid, "question": "GB 销售额合计"}).json()
        assert "Country" in first["question"] and "GB" in first["question"]
        answer = {"file_id": fid, "session_id": first["session_id"],
                  "clarification_id": first["clarification_id"], "choice": "cancel"}
        with patch("datatalk.agent_executor.execute_query") as query:
            assert "取消" in client.post(path, json=answer).json()["message"]
            assert client.post(path, json={**answer, "choice": "confirm"}).status_code == 400
            query.assert_not_called()


def test_product_grouped_and_filtered_nulls_and_negative_values():
    fid = upload_csv("items.csv", RETAIL)["file_id"]
    plan = {**ready(product(group_by=["Country"])), "confirmed": {"sum_product": "confirm"}}
    result = execute_plan(fid, plan)
    assert dict(result["rows"]) == {"GB": 10, "FR": -2.5, "DE": None}
    assert "GROUP BY" in result["sql"] and "空" in result["message"]
    filtered = execute_plan(fid, {**plan, **ready(GB, product())})
    assert filtered["rows"] == [[10]]


@pytest.mark.parametrize("row,expected", [
    ("100000,100000", 10000000000), ("0.5,0.125", 0.0625),
    ("1234567890123456.78,2", "2469135780246913.56"),
])
def test_product_precision(row, expected):
    fid = upload_csv("items.csv", f"Quantity,UnitPrice\n{row}\n".encode())["file_id"]
    result = execute_plan(fid, {**ready(product()), "confirmed": {"sum_product": "confirm"}})
    assert result["rows"] == [[expected]]


def test_multiple_metrics_share_filters_and_ignore_nulls_per_column():
    fid = upload_csv("items.csv", RETAIL)["file_id"]
    step = multi(("Quantity", "sum"), ("UnitPrice", "avg"), ("CustomerID", "distinct_count"))
    result = execute_plan(fid, {**ready(GB, step), "confirmed": {"multi_aggregate": "confirm"}})
    assert result["rows"] == [[6, 1.875, 2]]
    assert 'WHERE "Country" = ' in result["sql"]


@pytest.mark.parametrize("steps", [
    [product(left="Country")], [product(left="Quantity * UnitPrice")],
    [product(left="UnitPrice")], [product(group_by=["Country", "CustomerID"])],
    [product(group_by=["missing"])], [product(sql="SELECT 1")], [product(), GB],
    [DISTINCT, product()], [product(), DISTINCT],
    [multi(("Quantity", "sum"))], [multi(("Quantity", "sum"), ("Quantity", "sum"))],
    [multi(("Country", "count"), ("Country", "sum"))],
    [multi(("Country", "count"), ("missing", "max"))],
    [multi(("Quantity", "avg"), ("Quantity", "count"), ("Quantity", "max"), ("Quantity", "min"))],
    [multi(("Quantity", "count"), ("Quantity", "custom"))],
    [multi(("Quantity", "count"), ("Quantity", []))],
])
def test_executor_rejects_unsafe_or_unsupported_summaries(steps):
    fid = upload_csv("items.csv", RETAIL)["file_id"]
    with patch("datatalk.agent_executor.execute_query") as query, pytest.raises(DataError) as error:
        execute_plan(fid, {**ready(*steps), "confirmed": {steps[-1]["tool"]: "confirm"}})
    assert error.value.code == "INVALID_ARGUMENT"
    query.assert_not_called()


@pytest.mark.parametrize("step", [product(), DISTINCT])
def test_confirmation_required_at_execution(step):
    fid = upload_csv("items.csv", RETAIL)["file_id"]
    with pytest.raises(DataError, match="确认"):
        execute_plan(fid, ready(step))
