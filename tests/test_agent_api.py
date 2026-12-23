from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from datatalk import agent_api, database
from datatalk.app import app
from datatalk.sql_generator import GenerationError, ModelRefusal, ModelTimeout

ROOT = Path(__file__).resolve().parents[1]
SALES = (ROOT / "data/sample_sales.csv").read_bytes()
TIME = (ROOT / "data/sample_time.csv").read_bytes()

SIMPLE_PLAN = {
    "status": "ready",
    "steps": [
        {"tool": "filter", "arguments": {"field": "订单状态", "operator": "eq", "value": "已完成"}},
        {"tool": "aggregate", "arguments": {
            "measure": "订单金额", "operation": "sum",
            "group_by": ["商品类别"], "measure_kind": "other",
        }},
        {"tool": "sort", "arguments": {"field": "value", "direction": "desc"}},
        {"tool": "limit", "arguments": {"count": 2}},
    ],
}
TIME_PLAN = {
    "status": "ready",
    "steps": [
        {"tool": "calculate_duration", "arguments": {"start": "开始时间", "end": "结束时间"}},
        {"tool": "aggregate", "arguments": {
            "measure": "duration_seconds", "operation": "sum",
            "group_by": ["应用"], "measure_kind": "duration",
        }},
        {"tool": "sort", "arguments": {"field": "value", "direction": "desc"}},
    ],
}


@pytest.fixture
def client():
    agent_api._pending.clear()
    with TestClient(app) as client:
        yield client
    agent_api._pending.clear()


def upload(client, name, content):
    response = client.post("/api/files", files={"file": (name, content, "text/csv")})
    assert response.status_code == 200
    return response.json()["file_id"]


def test_simple_plan_returns_real_execution_result(client):
    file_id = upload(client, "sample_sales.csv", SALES)
    with patch("datatalk.agent_planner._request", return_value=SIMPLE_PLAN) as model:
        response = client.post("/api/agent/questions", json={
            "file_id": file_id, "question": "已完成订单中销售额前两名的商品类别",
        })
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["columns"] == ["商品类别", "value"]
    assert data["rows"] == [["食品", 650], ["家居", 532]]
    assert data["source"] == "sample_sales.csv"
    assert data["clarifications"] == {}
    assert data["plan"]["steps"][0]["tool"] == "filter"
    assert data["session_id"]
    assert model.call_count == 1


def test_duration_flow_keeps_server_plan_across_clarifications(client):
    file_id = upload(client, "sample_time.csv", TIME)
    with patch("datatalk.agent_planner._request", return_value=TIME_PLAN) as model:
        first = client.post("/api/agent/questions", json={
            "file_id": file_id, "question": "各应用的使用时长是多少？", "session_id": "session-1",
        })
        assert first.status_code == 200
        data = first.json()
        assert data["status"] == "clarification_required"
        assert data["id"] == "timezone"
        assert data["session_id"] == "session-1"
        assert "pending_plan" not in data
        session_id = data["session_id"]
        token = data["clarification_id"]

        for expected_id, choice in [
            ("cross_day", "Asia/Shanghai"),
            ("overlap", "split"),
            ("unit", "separate"),
        ]:
            response = client.post("/api/agent/questions", json={
                "file_id": file_id, "session_id": session_id,
                "clarification_id": token, "choice": choice,
            })
            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "clarification_required"
            assert data["id"] == expected_id
            assert data["session_id"] == session_id
            assert "pending_plan" not in data
            token = data["clarification_id"]

        final = client.post("/api/agent/questions", json={
            "file_id": file_id, "session_id": session_id,
            "clarification_id": token, "choice": "minutes",
        })
        assert final.status_code == 200
        data = final.json()
        assert data["status"] == "success"
        assert data["rows"] == [["浏览器", 210.0], ["编辑器", 120.0], ["零时长", 0.0]]
        assert data["clarifications"] == {
            "timezone": "Asia/Shanghai", "cross_day": "split",
            "overlap": "separate", "unit": "minutes",
        }
        assert data["plan"]["confirmed"] == data["clarifications"]
        assert data["session_id"] == session_id
        assert "已跳过" in data["message"]
        assert agent_api._pending == {}
        assert model.call_count == 1


@pytest.mark.parametrize("field", ["plan", "pending_plan", "confirmed"])
def test_client_supplied_plan_fields_are_rejected(client, field):
    file_id = upload(client, "sample_sales.csv", SALES)
    with patch("datatalk.agent_planner._request") as model:
        response = client.post("/api/agent/questions", json={
            "file_id": file_id, "question": "已完成订单的销售总额是多少？",
            field: {"status": "ready", "steps": []},
        })
    assert response.status_code == 422
    model.assert_not_called()


def test_clarification_binds_file_session_question_and_choice(client):
    file_id = upload(client, "sample_time.csv", TIME)
    with patch("datatalk.agent_planner._request", return_value=TIME_PLAN) as model:
        first = client.post("/api/agent/questions", json={
            "file_id": file_id, "question": "各应用的使用时长是多少？",
        }).json()
        token = first["clarification_id"]
        session_id = first["session_id"]

        wrong_session = client.post("/api/agent/questions", json={
            "file_id": file_id, "session_id": "other-session",
            "clarification_id": token, "choice": "Asia/Shanghai",
        })
        assert wrong_session.status_code == 400
        wrong_question = client.post("/api/agent/questions", json={
            "file_id": file_id, "session_id": session_id, "question": "另一个问题",
            "clarification_id": token, "choice": "Asia/Shanghai",
        })
        assert wrong_question.status_code == 400
        wrong_choice = client.post("/api/agent/questions", json={
            "file_id": file_id, "session_id": session_id,
            "clarification_id": token, "choice": "Mars",
        })
        assert wrong_choice.status_code == 400

        good = client.post("/api/agent/questions", json={
            "file_id": file_id, "session_id": session_id,
            "clarification_id": token, "choice": "Asia/Shanghai",
        })
        assert good.status_code == 200
        assert good.json()["id"] == "cross_day"
        reused = client.post("/api/agent/questions", json={
            "file_id": file_id, "session_id": session_id,
            "clarification_id": token, "choice": "Asia/Shanghai",
        })
        assert reused.status_code == 400
        assert model.call_count == 1


def test_file_replacement_invalidates_stored_clarification(client):
    file_id = upload(client, "sample_time.csv", TIME)
    with patch("datatalk.agent_planner._request", return_value=TIME_PLAN):
        first = client.post("/api/agent/questions", json={
            "file_id": file_id, "question": "各应用的使用时长是多少？",
        }).json()
    token = first["clarification_id"]
    session_id = first["session_id"]
    new_file_id = upload(client, "sample_sales.csv", SALES)

    old_file = client.post("/api/agent/questions", json={
        "file_id": file_id, "session_id": session_id,
        "clarification_id": token, "choice": "Asia/Shanghai",
    })
    assert old_file.status_code == 404
    other_file = client.post("/api/agent/questions", json={
        "file_id": new_file_id, "session_id": session_id,
        "clarification_id": token, "choice": "Asia/Shanghai",
    })
    assert other_file.status_code == 400


def test_expired_clarification_is_rejected(client):
    file_id = upload(client, "sample_time.csv", TIME)
    with patch("datatalk.agent_planner._request", return_value=TIME_PLAN):
        first = client.post("/api/agent/questions", json={
            "file_id": file_id, "question": "各应用的使用时长是多少？",
        }).json()
    with patch("datatalk.agent_api.monotonic", return_value=10**12):
        response = client.post("/api/agent/questions", json={
            "file_id": file_id, "session_id": first["session_id"],
            "clarification_id": first["clarification_id"], "choice": "Asia/Shanghai",
        })
    assert response.status_code == 400
    assert "失效" in response.json()["message"]


@pytest.mark.parametrize("bad_plan", [
    {"status": "ready", "steps": [{"tool": "delete_file", "arguments": {}}]},
    {"status": "ready", "steps": [{"tool": "aggregate", "arguments": {
        "measure": "不存在", "operation": "sum", "group_by": [], "measure_kind": "other",
    }}]},
])
def test_invalid_model_plan_is_rejected_before_execution(client, bad_plan):
    file_id = upload(client, "sample_sales.csv", SALES)
    with patch("datatalk.agent_planner._request", return_value=bad_plan), \
            patch("datatalk.agent_api.execute_plan") as execute:
        response = client.post("/api/agent/questions", json={
            "file_id": file_id, "question": "删除文件或按不存在的字段汇总",
        })
    assert response.status_code == 200
    assert response.json()["status"] == "error"
    assert response.json()["code"] == "NOT_ANALYZABLE"
    assert response.json()["message"]
    execute.assert_not_called()


@pytest.mark.parametrize("error, code, http_status", [
    (ModelRefusal("NO_SUCH_FIELD", "缺少字段"), "NO_SUCH_FIELD", 200),
    (ModelRefusal("POLICY_DENIED", "不支持写入"), "POLICY_DENIED", 403),
    (ModelTimeout("timeout"), "TIMEOUT", 408),
    (GenerationError("offline"), "DEPENDENCY_UNAVAILABLE", 503),
])
def test_planner_errors_are_mapped_to_readable_responses(client, error, code, http_status):
    file_id = upload(client, "sample_sales.csv", SALES)
    with patch("datatalk.agent_planner._request", side_effect=error):
        response = client.post("/api/agent/questions", json={
            "file_id": file_id, "question": "订单有多少笔？",
        })
    assert response.status_code == http_status
    assert response.json()["status"] == "error"
    assert response.json()["code"] == code
    assert response.json()["message"]
    assert "rows" not in response.json()


def test_unsupported_model_response_is_business_error(client):
    file_id = upload(client, "sample_sales.csv", SALES)
    with patch("datatalk.agent_planner._request", return_value={
        "status": "unsupported", "message": "不支持因果推断",
    }):
        response = client.post("/api/agent/questions", json={
            "file_id": file_id, "question": "分析销售变化的因果关系",
        })
    assert response.status_code == 200
    assert response.json()["status"] == "error"
    assert response.json()["code"] == "NOT_ANALYZABLE"
    assert "因果" in response.json()["message"]


def test_execution_error_is_returned_without_partial_rows(client, monkeypatch):
    file_id = upload(client, "sample_sales.csv", SALES)
    monkeypatch.setattr(database, "MAX_ROWS", 1)
    with patch("datatalk.agent_planner._request", return_value=SIMPLE_PLAN):
        response = client.post("/api/agent/questions", json={
            "file_id": file_id, "question": "已完成订单中销售额前两名的商品类别",
        })
    assert response.status_code == 400
    assert response.json()["status"] == "error"
    assert response.json()["code"] == "RESOURCE_EXCEEDED"
    assert response.json()["message"]
    assert "rows" not in response.json()


def test_unknown_file_is_rejected_before_model_call(client):
    with patch("datatalk.agent_planner._request") as model:
        response = client.post("/api/agent/questions", json={
            "file_id": "missing-file", "question": "订单有多少笔？",
        })
    assert response.status_code == 404
    assert response.json()["code"] == "INVALID_ARGUMENT"
    model.assert_not_called()


def test_initial_request_requires_question_or_valid_clarification(client):
    file_id = upload(client, "sample_sales.csv", SALES)
    missing_question = client.post("/api/agent/questions", json={"file_id": file_id})
    assert missing_question.status_code == 400
    choice_without_token = client.post("/api/agent/questions", json={
        "file_id": file_id, "choice": "completed",
    })
    assert choice_without_token.status_code == 400


@pytest.mark.parametrize("raw,input_unit,output_unit,expected", [
    (120, "minutes", "hours", 2),
    (180, "seconds", "minutes", 3),
    (45, "minutes", "minutes", 45),
    (2, "hours", "seconds", 7200),
])
def test_existing_duration_input_and_output_units(client, raw, input_unit, output_unit, expected):
    file_id = upload(client, "time.csv", f"日期,应用名称,使用时长\n2026-12-01,浏览器,{raw}\n".encode())
    candidate = {"status": "ready", "steps": [
        {"tool": "filter", "arguments": {"field": "应用名称", "operator": "eq", "value": "浏览器"}},
        {"tool": "aggregate", "arguments": {"measure": "使用时长", "operation": "sum", "group_by": ["应用名称"], "measure_kind": "duration"}},
    ]}
    with patch("datatalk.agent_planner._request", return_value=candidate) as model:
        first = client.post("/api/agent/questions", json={"file_id": file_id, "question": "浏览器使用时长是多少？"}).json()
        assert first["id"] == "input_unit"
        second = client.post("/api/agent/questions", json={"file_id": file_id, "session_id": first["session_id"],
                             "clarification_id": first["clarification_id"], "choice": input_unit}).json()
        assert second["id"] == "output_unit"
        final = client.post("/api/agent/questions", json={"file_id": file_id, "session_id": first["session_id"],
                            "clarification_id": second["clarification_id"], "choice": output_unit})
    assert final.status_code == 200
    assert final.json()["rows"] == [["浏览器", expected]]
    assert final.json()["unit"] == output_unit
    assert final.json()["clarifications"] == {"input_unit": input_unit, "output_unit": output_unit}
    assert model.call_count == 1


def test_existing_duration_count_is_record_count_without_units(client):
    file_id = upload(client, "time.csv", "应用名称,使用时长\n浏览器,120\n浏览器,60\n".encode())
    candidate = {"status": "ready", "steps": [
        {"tool": "aggregate", "arguments": {"measure": "使用时长", "operation": "count", "group_by": [], "measure_kind": "duration"}},
    ]}
    with patch("datatalk.agent_planner._request", return_value=candidate):
        result = client.post("/api/agent/questions", json={"file_id": file_id, "question": "时长记录有多少条？"}).json()
    assert result["status"] == "success"
    assert result["rows"] == [[2]]
    assert result["clarifications"] == {}
    assert "unit" not in result


def test_existing_duration_average_converts_after_aggregation(client):
    file_id = upload(client, "time.csv", "应用名称,使用时长\n浏览器,120\n浏览器,60\n".encode())
    candidate = {"status": "ready", "steps": [
        {"tool": "aggregate", "arguments": {"measure": "使用时长", "operation": "avg", "group_by": [], "measure_kind": "duration"}},
    ]}
    with patch("datatalk.agent_planner._request", return_value=candidate):
        a = client.post("/api/agent/questions", json={"file_id": file_id, "question": "平均使用时长是多少小时？"}).json()
        b = client.post("/api/agent/questions", json={"file_id": file_id, "session_id": a["session_id"],
                        "clarification_id": a["clarification_id"], "choice": "minutes"}).json()
        result = client.post("/api/agent/questions", json={"file_id": file_id, "session_id": a["session_id"],
                             "clarification_id": b["clarification_id"], "choice": "hours"}).json()
    assert result["rows"] == [[1.5]]
    assert result["unit"] == "hours"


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


def test_detail_plan_runs_without_aggregate_through_agent_api(client):
    file_id = upload(client, "weather.csv", WEATHER.encode())
    plan = {"status": "ready", "steps": [
        {"tool": "select", "arguments": {"fields": ["日期", "温度"]}},
        {"tool": "sort", "arguments": {"field": "温度", "direction": "desc"}},
        {"tool": "limit", "arguments": {"count": 10}},
    ]}
    with patch("datatalk.agent_planner._request", return_value=plan) as model:
        response = client.post("/api/agent/questions", json={
            "file_id": file_id, "question": "温度最高的前10条记录",
        })
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "success"
    assert data["columns"] == ["日期", "温度"]
    assert data["rows"] == [
        ["2026-01-05", 25],
        ["2026-01-02", 20],
        ["2026-01-03", 20],
        ["2026-01-01", 15],
        ["2026-01-01", 10],
        ["2026-01-04", None],
    ]
    assert [step["tool"] for step in data["plan"]["steps"]] == ["select", "sort", "limit"]
    assert data["clarifications"] == {}
    assert "仅返回前 10 行" in data["message"]
    assert model.call_count == 1


def test_distinct_count_plan_runs_through_agent_api(client):
    file_id = upload(client, "students.csv", STUDENTS.encode())
    plan = {"status": "ready", "steps": [
        {"tool": "filter", "arguments": {"field": "成绩", "operator": "gte", "value": 60}},
        {"tool": "aggregate", "arguments": {
            "measure": "学号", "operation": "distinct_count",
            "group_by": [], "measure_kind": "other",
        }},
    ]}
    with patch("datatalk.agent_planner._request", return_value=plan):
        response = client.post("/api/agent/questions", json={
            "file_id": file_id, "question": "成绩达到60分的学生人数",
        })
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "success"
    assert data["columns"] == ["value"]
    assert data["rows"] == [[4]]
    assert data["plan"]["steps"][1]["arguments"]["operation"] == "distinct_count"
    assert data["clarifications"] == {}


def test_people_count_plan_using_plain_count_is_rejected(client):
    file_id = upload(client, "students.csv", STUDENTS.encode())
    plan = {"status": "ready", "steps": [
        {"tool": "filter", "arguments": {"field": "成绩", "operator": "gte", "value": 60}},
        {"tool": "aggregate", "arguments": {
            "measure": "学号", "operation": "count",
            "group_by": [], "measure_kind": "other",
        }},
    ]}
    with patch("datatalk.agent_planner._request", return_value=plan) as model:
        response = client.post("/api/agent/questions", json={
            "file_id": file_id, "question": "成绩达到60分的学生人数",
        })
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "error"
    assert data["code"] == "NOT_ANALYZABLE"
    assert "distinct_count" in data["message"]
    assert "rows" not in data
    assert model.call_count == 1


def test_day_grain_ambiguity_is_returned_without_rows(client):
    file_id = upload(client, "weather.csv", WEATHER.encode())
    plan = {"status": "ready", "steps": [
        {"tool": "select", "arguments": {"fields": ["日期", "温度"]}},
        {"tool": "sort", "arguments": {"field": "温度", "direction": "desc"}},
        {"tool": "limit", "arguments": {"count": 2}},
    ]}
    with patch("datatalk.agent_planner._request", return_value=plan):
        response = client.post("/api/agent/questions", json={
            "file_id": file_id, "question": "温度最高的2天",
        })
    assert response.status_code == 400
    data = response.json()
    assert data["status"] == "error"
    assert data["code"] == "NOT_ANALYZABLE"
    assert "同一天多条记录" in data["message"]
    assert "rows" not in data
