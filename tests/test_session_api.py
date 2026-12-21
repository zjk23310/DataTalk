from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from datatalk import data_service, history
from datatalk.app import app
from datatalk.errors import DataError

ROOT = Path(__file__).resolve().parents[1]
SALES = (ROOT / "data/sample_sales.csv").read_bytes()
TIME = (ROOT / "data/sample_time.csv").read_bytes()

SALES_PLAN = {
    "status": "ready",
    "steps": [
        {"tool": "filter", "arguments": {"field": "订单状态", "operator": "eq", "value": "已完成"}},
        {"tool": "aggregate", "arguments": {
            "measure": "订单金额", "operation": "sum",
            "group_by": ["商品类别"], "measure_kind": "other",
        }},
        {"tool": "sort", "arguments": {"field": "value", "direction": "desc"}},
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
SALES_QUESTION = "已完成订单的订单金额合计是多少？"
TIME_QUESTION = "各应用的使用时长是多少？"
SALES_ROWS = [["食品", 650], ["家居", 532], ["文具", 250]]
TIME_ROWS = [["浏览器", 210.0], ["编辑器", 120.0], ["零时长", 0.0]]
TIME_CONFIRMED = {
    "timezone": "Asia/Shanghai", "cross_day": "split",
    "overlap": "separate", "unit": "minutes",
}


@pytest.fixture
def client():
    with TestClient(app) as client:
        yield client


def upload(client, name, content):
    response = client.post("/api/files", files={"file": (name, content, "text/csv")})
    assert response.status_code == 200, response.text
    return response.json()


def create_session(client, file_id, title=None):
    body = {"file_id": file_id}
    if title is not None:
        body["title"] = title
    response = client.post("/api/sessions", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def simulate_restart():
    if data_service._current is not None:
        data_service._current.db.close()
    data_service._current = None
    history.reset_store()


def test_cors_preflight_allows_session_delete(client):
    response = client.options(
        "/api/sessions/missing",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "DELETE",
        },
    )
    assert response.status_code == 200
    assert "DELETE" in response.headers["access-control-allow-methods"]


def test_upload_persists_csv_and_session_can_be_listed_and_opened(client):
    info = upload(client, "sample_sales.csv", SALES)
    file_id = info["file_id"]
    root = history.default_data_dir()
    assert (root / "history.sqlite3").is_file()
    assert (root / "files" / f"{file_id}.csv").read_bytes() == SALES

    session = create_session(client, file_id)
    session_id = session["session_id"]
    assert session["title"] == "sample_sales.csv"
    assert session["file"]["available"] is True
    assert session["file"]["row_count"] == 12
    assert session["messages"] == []

    listing = client.get("/api/sessions")
    assert listing.status_code == 200
    sessions = listing.json()["sessions"]
    assert len(sessions) == 1
    assert sessions[0]["session_id"] == session_id
    assert sessions[0]["file"]["available"] is True
    assert sessions[0]["message_count"] == 0

    detail = client.get(f"/api/sessions/{session_id}")
    assert detail.status_code == 200
    assert detail.json()["file"]["filename"] == "sample_sales.csv"
    assert detail.json()["messages"] == []


def test_persistence_failure_keeps_previous_file_usable(client, monkeypatch):
    info = upload(client, "sample_sales.csv", SALES)
    first_id = info["file_id"]

    def failing_save(self, file_id, metadata, content):
        raise DataError("DEPENDENCY_UNAVAILABLE", "存储不可写", 503)

    monkeypatch.setattr(history.HistoryStore, "save_upload", failing_save)
    response = client.post("/api/files", files={"file": ("sample_sales.csv", SALES, "text/csv")})
    assert response.status_code == 503
    assert response.json()["code"] == "DEPENDENCY_UNAVAILABLE"
    assert "存储不可写" in response.json()["message"]

    schema = data_service.get_schema(first_id)
    assert len(schema.columns) == 8
    assert history.get_store().get_file(first_id) is not None


def test_question_result_is_persisted_and_returned_from_history(client):
    file_id = upload(client, "sample_sales.csv", SALES)["file_id"]
    session_id = create_session(client, file_id)["session_id"]
    with patch("datatalk.agent_planner._request", return_value=SALES_PLAN) as model:
        response = client.post(f"/api/sessions/{session_id}/questions", json={"question": SALES_QUESTION})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "success"
    assert data["rows"] == SALES_ROWS
    assert data["source"] == "sample_sales.csv"
    assert data["session_id"] == session_id
    assert data["message_id"]
    assert data["clarifications"] == {}
    assert model.call_count == 1

    detail = client.get(f"/api/sessions/{session_id}").json()
    assert len(detail["messages"]) == 1
    message = detail["messages"][0]
    assert message["status"] == "success"
    assert message["question"] == SALES_QUESTION
    assert message["result"]["rows"] == SALES_ROWS
    assert message["result"]["sql"]
    assert message["result"]["message_id"] == data["message_id"]
    assert message["clarification"] is None
    assert message["error"] is None

    listed = client.get("/api/sessions").json()["sessions"][0]
    assert listed["message_count"] == 1
    assert listed["last_question"] == SALES_QUESTION


def test_clarification_state_survives_restart_and_continues(client):
    file_id = upload(client, "sample_time.csv", TIME)["file_id"]
    session_id = create_session(client, file_id)["session_id"]
    with patch("datatalk.agent_planner._request", return_value=TIME_PLAN) as model:
        first = client.post(f"/api/sessions/{session_id}/questions", json={"question": TIME_QUESTION})
    assert first.status_code == 200, first.text
    data = first.json()
    assert data["status"] == "clarification_required"
    assert data["id"] == "timezone"
    assert data["expires_at"]
    token = data["clarification_id"]
    assert token
    assert model.call_count == 1

    detail = client.get(f"/api/sessions/{session_id}").json()
    pending = detail["messages"][0]
    assert pending["status"] == "clarification_required"
    assert pending["clarification"]["id"] == "timezone"
    assert pending["clarification"]["clarification_id"] == token

    simulate_restart()
    with patch("datatalk.agent_planner._request", return_value=TIME_PLAN) as model:
        for expected, choice in [("cross_day", "Asia/Shanghai"), ("overlap", "split"), ("unit", "separate")]:
            response = client.post(
                f"/api/sessions/{session_id}/questions",
                json={"clarification_id": token, "choice": choice},
            )
            assert response.status_code == 200, response.text
            data = response.json()
            assert data["status"] == "clarification_required"
            assert data["id"] == expected
            token = data["clarification_id"]
        final = client.post(
            f"/api/sessions/{session_id}/questions",
            json={"clarification_id": token, "choice": "minutes"},
        )
        assert final.status_code == 200, final.text
        data = final.json()
        assert data["status"] == "success"
        assert data["rows"] == TIME_ROWS
        assert data["clarifications"] == TIME_CONFIRMED
        assert data["message_id"] == pending["message_id"]
        model.assert_not_called()

    detail = client.get(f"/api/sessions/{session_id}").json()
    assert len(detail["messages"]) == 1
    message = detail["messages"][0]
    assert message["status"] == "success"
    assert message["confirmed"] == TIME_CONFIRMED
    assert message["clarification"] is None
    assert message["result"]["rows"] == TIME_ROWS
    assert message["result"]["plan"]["steps"][0]["tool"] == "calculate_duration"


def test_saved_clarification_does_not_need_model_config_after_restart(client, monkeypatch):
    file_id = upload(client, "sample_time.csv", TIME)["file_id"]
    session_id = create_session(client, file_id)["session_id"]
    with patch("datatalk.agent_planner._request", return_value=TIME_PLAN):
        first = client.post(f"/api/sessions/{session_id}/questions", json={"question": TIME_QUESTION})
    token = first.json()["clarification_id"]

    simulate_restart()
    def missing_config():
        raise ValueError("missing config")

    monkeypatch.setattr("datatalk.session_api.load_config", missing_config)
    for choice in ("Asia/Shanghai", "split", "separate"):
        response = client.post(
            f"/api/sessions/{session_id}/questions",
            json={"clarification_id": token, "choice": choice},
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "clarification_required"
        token = response.json()["clarification_id"]
    final = client.post(
        f"/api/sessions/{session_id}/questions",
        json={"clarification_id": token, "choice": "minutes"},
    )
    assert final.status_code == 200, final.text
    assert final.json()["status"] == "success"
    assert final.json()["rows"] == TIME_ROWS


def test_new_question_after_restart_uses_persisted_csv(client):
    file_id = upload(client, "sample_sales.csv", SALES)["file_id"]
    session_id = create_session(client, file_id)["session_id"]
    with patch("datatalk.agent_planner._request", return_value=SALES_PLAN):
        first = client.post(f"/api/sessions/{session_id}/questions", json={"question": SALES_QUESTION})
    assert first.json()["status"] == "success"

    simulate_restart()
    with patch("datatalk.agent_planner._request", return_value=SALES_PLAN) as model:
        second = client.post(f"/api/sessions/{session_id}/questions", json={"question": SALES_QUESTION})
    assert second.status_code == 200, second.text
    assert second.json()["status"] == "success"
    assert second.json()["rows"] == SALES_ROWS
    assert model.call_count == 1

    detail = client.get(f"/api/sessions/{session_id}").json()
    assert [message["status"] for message in detail["messages"]] == ["success", "success"]
    assert detail["messages"][1]["result"]["rows"] == SALES_ROWS


def test_missing_csv_is_reported_and_history_stays_readable(client):
    file_id = upload(client, "sample_sales.csv", SALES)["file_id"]
    session_id = create_session(client, file_id)["session_id"]
    with patch("datatalk.agent_planner._request", return_value=SALES_PLAN):
        first = client.post(f"/api/sessions/{session_id}/questions", json={"question": SALES_QUESTION})
    assert first.json()["status"] == "success"

    (history.default_data_dir() / "files" / f"{file_id}.csv").unlink()
    listed = client.get("/api/sessions").json()["sessions"][0]
    assert listed["file"]["available"] is False
    assert "缺失" in listed["file"]["message"]

    detail = client.get(f"/api/sessions/{session_id}")
    assert detail.status_code == 200
    data = detail.json()
    assert data["file"]["available"] is False
    assert "缺失" in data["file"]["message"]
    assert len(data["messages"]) == 1
    assert data["messages"][0]["result"]["rows"] == SALES_ROWS

    with patch("datatalk.agent_planner._request", return_value=SALES_PLAN) as model:
        response = client.post(f"/api/sessions/{session_id}/questions", json={"question": SALES_QUESTION})
    assert response.status_code == 404
    error = response.json()
    assert error["status"] == "error"
    assert error["code"] == "INVALID_ARGUMENT"
    assert "缺失" in error["message"]
    model.assert_not_called()

    detail = client.get(f"/api/sessions/{session_id}").json()
    assert len(detail["messages"]) == 2
    assert detail["messages"][1]["status"] == "error"
    assert "缺失" in detail["messages"][1]["error"]["message"]


def test_changed_csv_is_detected_by_hash(client):
    file_id = upload(client, "sample_sales.csv", SALES)["file_id"]
    session_id = create_session(client, file_id)["session_id"]
    path = history.default_data_dir() / "files" / f"{file_id}.csv"
    content = bytearray(path.read_bytes())
    index = content.find(b"160")
    assert index >= 0
    content[index:index + 3] = b"161"
    path.write_bytes(content)

    detail = client.get(f"/api/sessions/{session_id}")
    assert detail.status_code == 200
    assert detail.json()["file"]["available"] is False
    assert "变化或损坏" in detail.json()["file"]["message"]

    with patch("datatalk.agent_planner._request", return_value=SALES_PLAN) as model:
        response = client.post(f"/api/sessions/{session_id}/questions", json={"question": SALES_QUESTION})
    assert response.status_code == 409
    assert response.json()["code"] == "INVALID_ARGUMENT"
    assert "变化或损坏" in response.json()["message"]
    model.assert_not_called()


def test_delete_session_removes_history_and_unreferenced_csv(client):
    file_id = upload(client, "sample_sales.csv", SALES)["file_id"]
    session_id = create_session(client, file_id)["session_id"]
    path = history.default_data_dir() / "files" / f"{file_id}.csv"
    assert path.exists()

    response = client.delete(f"/api/sessions/{session_id}")
    assert response.status_code == 200
    assert response.json()["status"] == "success"
    assert response.json()["file_deleted"] is True
    assert not path.exists()
    assert client.get(f"/api/sessions/{session_id}").status_code == 404
    assert client.get("/api/sessions").json()["sessions"] == []


def test_delete_one_session_keeps_csv_shared_with_another(client):
    file_id = upload(client, "sample_sales.csv", SALES)["file_id"]
    first = create_session(client, file_id, "A")["session_id"]
    second = create_session(client, file_id, "B")["session_id"]
    path = history.default_data_dir() / "files" / f"{file_id}.csv"

    response = client.delete(f"/api/sessions/{first}")
    assert response.json()["file_deleted"] is False
    assert path.exists()
    response = client.delete(f"/api/sessions/{second}")
    assert response.json()["file_deleted"] is True
    assert not path.exists()


def test_session_question_rejects_plan_fields_and_invalid_clarifications(client):
    file_id = upload(client, "sample_sales.csv", SALES)["file_id"]
    session_id = create_session(client, file_id)["session_id"]

    extra = client.post(f"/api/sessions/{session_id}/questions", json={
        "question": SALES_QUESTION, "plan": {"steps": []},
    })
    assert extra.status_code == 422
    missing = client.post(f"/api/sessions/{session_id}/questions", json={})
    assert missing.status_code == 400
    choice_without_token = client.post(
        f"/api/sessions/{session_id}/questions", json={"choice": "x"},
    )
    assert choice_without_token.status_code == 400
    invalid_token = client.post(f"/api/sessions/{session_id}/questions", json={
        "clarification_id": "missing", "choice": "x",
    })
    assert invalid_token.status_code == 400
    assert "澄清已失效" in invalid_token.json()["message"]
    assert client.get(f"/api/sessions/{session_id}").json()["messages"] == []


def test_session_creation_requires_persisted_file(client):
    assert client.get("/api/sessions").json()["sessions"] == []
    unknown = client.post("/api/sessions", json={"file_id": "missing"})
    assert unknown.status_code == 404
    assert client.get("/api/sessions/missing").status_code == 404
    assert client.delete("/api/sessions/missing").status_code == 404

    file_id = upload(client, "sample_sales.csv", SALES)["file_id"]
    (history.default_data_dir() / "files" / f"{file_id}.csv").unlink()
    missing = client.post("/api/sessions", json={"file_id": file_id})
    assert missing.status_code == 404
    assert "缺失" in missing.json()["message"]
