from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from datatalk.app import app


def step(tool, **arguments):
    return {"tool": tool, "arguments": arguments}


def total(field="金额", group="区域"):
    return step("aggregate", group_by=[group], measure=field, operation="sum", measure_kind="other")


@pytest.fixture
def session():
    with TestClient(app) as client:
        data = "区域,类型,数量,金额\n东,A,2,10\n西,A,1,20\n东,B,4,20\n".encode()
        fid = client.post("/api/files", files={"file": ("sample.csv", data)}).json()["file_id"]
        sid = client.post("/api/sessions", json={"file_id": fid}).json()["session_id"]
        yield client, f"/api/sessions/{sid}", fid


def ask(client, url, steps, question):
    with patch("datatalk.agent_planner._request", return_value={"status": "ready", "steps": steps}):
        result = client.post(url + "/questions", json={"question": question}).json()
    if result["status"] == "clarification_required":
        result = client.post(url + "/questions", json={
            "clarification_id": result["clarification_id"], "choice": "confirm",
        }).json()
    assert result["status"] == "success", result
    return result


def test_edit_result_without_model_and_preserve_original(session):
    client, url, fid = session
    old = ask(client, url, [total()], "按区域统计金额合计")
    edit = url + f'/messages/{old["message_id"]}/rerun'
    steps = [step("filter", field="区域", operator="eq", value="东"), total("数量", "类型"),
             step("sort", field="value", direction="desc"), step("limit", count=1)]
    with patch("datatalk.agent_planner._request", side_effect=AssertionError):
        new = client.post(edit, json={"file_id": fid, "steps": steps}).json()
        assert new["rows"] == [["B", 4]]
        assert new["context"]["referenced_message_id"] == old["message_id"]
        messages = client.get(url).json()["messages"]
        assert len(messages) == 2
        assert messages[0]["result"]["rows"] == old["rows"]
        assert messages[1]["result"]["plan"]["steps"] == steps
        assert client.post(edit, json={"file_id": fid, "steps": [total()], "sql": "SELECT 1"}).status_code == 422
        assert client.post(edit, json={"file_id": fid, "steps": [total("未知字段")]}).status_code == 400
        assert client.post(edit, json={"file_id": fid, "steps": [step("select", fields=["金额"])]}).status_code == 400
        assert client.post(edit, json={"file_id": "other", "steps": steps}).status_code == 409
        other = client.post("/api/sessions", json={"file_id": fid}).json()["session_id"]
        assert client.post(f'/api/sessions/{other}/messages/{old["message_id"]}/rerun',
                           json={"file_id": fid, "steps": steps}).status_code == 404


def test_change_formula_and_filter_requires_new_confirmation(session):
    client, url, fid = session
    args = dict(name="计算列", left="金额", right="数量")
    orig = [step("derive", operator="multiply", **args), total("计算列")]
    old = ask(client, url, orig, "按区域统计金额乘数量")
    steps = [step("filter", field="区域", operator="eq", value="西"),
             step("derive", operator="divide", **args), total("计算列")]
    with patch("datatalk.agent_planner._request", side_effect=AssertionError):
        edited = client.post(url + f'/messages/{old["message_id"]}/rerun',
                             json={"file_id": fid, "steps": steps}).json()
        assert edited["status"] == "clarification_required"
        assert "金额 / 数量" in edited["question"] and "西" in edited["question"]
        result = client.post(url + "/questions", json={
            "clarification_id": edited["clarification_id"], "choice": "confirm",
        }).json()
        assert result["rows"] == [["西", 20]]
        assert result["context"]["referenced_message_id"] == old["message_id"]
