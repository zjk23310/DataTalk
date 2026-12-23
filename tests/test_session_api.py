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
STATUS_COMPARE_PLAN = {
    "status": "ready",
    "steps": [
        {"tool": "aggregate", "arguments": {
            "measure": "订单金额", "operation": "sum",
            "group_by": ["订单状态"], "measure_kind": "other",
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


def two_file_session(client):
    first = upload(client, "sample_sales.csv", SALES)
    second = upload(client, "sample_time.csv", TIME)
    session = create_session(client, first["file_id"])
    response = client.post(
        f"/api/sessions/{session['session_id']}/files",
        json={"file_id": second["file_id"]},
    )
    assert response.status_code == 200, response.text
    return session["session_id"], first["file_id"], second["file_id"], response.json()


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
    assert session["file"]["position"] == 0
    assert session["file"]["role"] == "primary"
    assert len(session["files"]) == 1
    assert session["files"][0]["file_id"] == file_id
    assert session["files"][0]["position"] == 0
    assert session["files_available"] is True
    assert session["files_message"] == ""
    assert session["messages"] == []

    listing = client.get("/api/sessions")
    assert listing.status_code == 200
    sessions = listing.json()["sessions"]
    assert len(sessions) == 1
    assert sessions[0]["session_id"] == session_id
    assert sessions[0]["file"]["available"] is True
    assert len(sessions[0]["files"]) == 1
    assert sessions[0]["files_available"] is True
    assert sessions[0]["message_count"] == 0

    detail = client.get(f"/api/sessions/{session_id}")
    assert detail.status_code == 200
    assert detail.json()["file"]["filename"] == "sample_sales.csv"
    assert len(detail.json()["files"]) == 1
    assert detail.json()["files_available"] is True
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
    assert listed["files_available"] is False
    assert "第一份数据表" in listed["files_message"]

    detail = client.get(f"/api/sessions/{session_id}")
    assert detail.status_code == 200
    data = detail.json()
    assert data["file"]["available"] is False
    assert "缺失" in data["file"]["message"]
    assert data["files_available"] is False
    assert "第一份数据表" in data["files_message"]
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
    assert response.json()["file_ids"] == [file_id]
    assert response.json()["files_deleted"] == [file_id]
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


def test_attach_second_file_and_view_both_files(client):
    first = upload(client, "sample_sales.csv", SALES)
    second = upload(client, "sample_time.csv", TIME)
    session = create_session(client, first["file_id"])
    assert len(session["files"]) == 1
    response = client.post(
        f"/api/sessions/{session['session_id']}/files",
        json={"file_id": second["file_id"]},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert [item["file_id"] for item in data["files"]] == [first["file_id"], second["file_id"]]
    assert [item["position"] for item in data["files"]] == [0, 1]
    assert [item["role"] for item in data["files"]] == ["primary", "secondary"]
    assert [item["filename"] for item in data["files"]] == ["sample_sales.csv", "sample_time.csv"]
    assert [item["row_count"] for item in data["files"]] == [12, 10]
    assert all(item["available"] for item in data["files"])
    assert data["file"]["file_id"] == first["file_id"]
    assert data["file"]["position"] == 0
    assert data["files_available"] is True
    assert data["files_message"] == ""

    detail = client.get(f"/api/sessions/{session['session_id']}").json()
    assert [item["file_id"] for item in detail["files"]] == [first["file_id"], second["file_id"]]
    listed = client.get("/api/sessions").json()["sessions"][0]
    assert [item["file_id"] for item in listed["files"]] == [first["file_id"], second["file_id"]]
    assert listed["files_available"] is True
    assert listed["files_message"] == ""
    root = history.default_data_dir()
    assert (root / "files" / f"{first['file_id']}.csv").exists()
    assert (root / "files" / f"{second['file_id']}.csv").exists()


def test_two_files_survive_restart_and_primary_question_still_works(client):
    session_id, first_id, second_id, _ = two_file_session(client)
    simulate_restart()

    detail = client.get(f"/api/sessions/{session_id}")
    assert detail.status_code == 200
    data = detail.json()
    assert [item["file_id"] for item in data["files"]] == [first_id, second_id]
    assert [item["filename"] for item in data["files"]] == ["sample_sales.csv", "sample_time.csv"]
    assert [item["position"] for item in data["files"]] == [0, 1]
    assert all(item["available"] for item in data["files"])
    assert data["files_available"] is True

    with patch("datatalk.agent_planner._request", return_value=SALES_PLAN) as model:
        response = client.post(
            f"/api/sessions/{session_id}/questions",
            json={"question": SALES_QUESTION},
        )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "success"
    assert result["source"] == "sample_sales.csv"
    assert result["rows"] == SALES_ROWS
    assert model.call_count == 1
    detail = client.get(f"/api/sessions/{session_id}").json()
    assert len(detail["files"]) == 2
    assert detail["messages"][0]["status"] == "success"


def test_missing_second_file_warns_and_can_be_detached(client):
    session_id, first_id, second_id, _ = two_file_session(client)
    with patch("datatalk.agent_planner._request", return_value=SALES_PLAN):
        first_question = client.post(
            f"/api/sessions/{session_id}/questions",
            json={"question": SALES_QUESTION},
        )
    assert first_question.json()["status"] == "success"

    (history.default_data_dir() / "files" / f"{second_id}.csv").unlink()
    detail = client.get(f"/api/sessions/{session_id}").json()
    assert detail["files"][0]["available"] is True
    assert detail["files"][1]["available"] is False
    assert "缺失" in detail["files"][1]["message"]
    assert detail["files_available"] is False
    assert "第二份数据表" in detail["files_message"]
    assert "sample_time.csv" in detail["files_message"]
    assert len(detail["messages"]) == 1

    listed = client.get("/api/sessions").json()["sessions"][0]
    assert listed["files_available"] is False
    assert "第二份数据表" in listed["files_message"]

    with patch("datatalk.agent_planner._request", return_value=SALES_PLAN) as model:
        failed = client.post(
            f"/api/sessions/{session_id}/questions",
            json={"question": SALES_QUESTION},
        )
    assert failed.status_code == 404
    error = failed.json()
    assert error["code"] == "INVALID_ARGUMENT"
    assert "第二份数据表" in error["message"]
    assert "缺失" in error["message"]
    model.assert_not_called()

    detail = client.get(f"/api/sessions/{session_id}").json()
    assert len(detail["messages"]) == 2
    assert detail["messages"][1]["status"] == "error"
    assert "第二份数据表" in detail["messages"][1]["error"]["message"]

    detached = client.delete(f"/api/sessions/{session_id}/files/{second_id}")
    assert detached.status_code == 200, detached.text
    data = detached.json()
    assert data["removed_file_id"] == second_id
    assert data["file_deleted"] is True
    assert [item["file_id"] for item in data["files"]] == [first_id]
    assert data["files_available"] is True
    assert data["files_message"] == ""
    assert len(data["messages"]) == 2
    assert history.get_store().get_file(second_id) is None

    with patch("datatalk.agent_planner._request", return_value=SALES_PLAN):
        after = client.post(
            f"/api/sessions/{session_id}/questions",
            json={"question": SALES_QUESTION},
        )
    assert after.status_code == 200, after.text
    assert after.json()["status"] == "success"
    assert after.json()["rows"] == SALES_ROWS
    detail = client.get(f"/api/sessions/{session_id}").json()
    assert len(detail["messages"]) == 3
    assert detail["messages"][2]["status"] == "success"


def test_attach_rejects_third_duplicate_unknown_and_missing_file(client):
    session_id, first_id, second_id, _ = two_file_session(client)
    duplicate_second = client.post(
        f"/api/sessions/{session_id}/files", json={"file_id": second_id},
    )
    assert duplicate_second.status_code == 409
    assert "已关联" in duplicate_second.json()["message"]

    duplicate_primary = client.post(
        f"/api/sessions/{session_id}/files", json={"file_id": first_id},
    )
    assert duplicate_primary.status_code == 409
    assert "已关联" in duplicate_primary.json()["message"]

    third = upload(client, "sample_sales.csv", SALES)
    third_attach = client.post(
        f"/api/sessions/{session_id}/files", json={"file_id": third["file_id"]},
    )
    assert third_attach.status_code == 200
    assert [item["file_id"] for item in third_attach.json()["files"]] == [first_id, second_id, third["file_id"]]

    extra = client.post(
        f"/api/sessions/{session_id}/files",
        json={"file_id": third["file_id"], "position": 0},
    )
    assert extra.status_code == 422

    other_session = create_session(client, first_id)
    unknown = client.post(
        f"/api/sessions/{other_session['session_id']}/files",
        json={"file_id": "missing"},
    )
    assert unknown.status_code == 404

    missing = upload(client, "sample_sales.csv", SALES)
    (history.default_data_dir() / "files" / f"{missing['file_id']}.csv").unlink()
    missing_attach = client.post(
        f"/api/sessions/{other_session['session_id']}/files",
        json={"file_id": missing["file_id"]},
    )
    assert missing_attach.status_code == 404
    assert "缺失" in missing_attach.json()["message"]

    detail = client.get(f"/api/sessions/{session_id}").json()
    assert [item["file_id"] for item in detail["files"]] == [first_id, second_id, third["file_id"]]


def test_detach_primary_is_rejected(client):
    session_id, first_id, second_id, _ = two_file_session(client)
    primary = client.delete(f"/api/sessions/{session_id}/files/{first_id}")
    assert primary.status_code == 409
    assert "第一份数据表" in primary.json()["message"]

    unknown = client.delete(f"/api/sessions/{session_id}/files/missing")
    assert unknown.status_code == 404
    detail = client.get(f"/api/sessions/{session_id}").json()
    assert [item["file_id"] for item in detail["files"]] == [first_id, second_id]


def test_delete_two_file_session_cleans_up_both_files(client):
    session_id, first_id, second_id, _ = two_file_session(client)
    root = history.default_data_dir()
    first_path = root / "files" / f"{first_id}.csv"
    second_path = root / "files" / f"{second_id}.csv"
    assert first_path.exists()
    assert second_path.exists()

    response = client.delete(f"/api/sessions/{session_id}")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["file_id"] == first_id
    assert data["file_deleted"] is True
    assert data["file_ids"] == [first_id, second_id]
    assert data["files_deleted"] == [first_id, second_id]
    assert not first_path.exists()
    assert not second_path.exists()
    assert client.get(f"/api/sessions/{session_id}").status_code == 404
    assert history.get_store().get_file(first_id) is None
    assert history.get_store().get_file(second_id) is None


@pytest.mark.parametrize("question", [
    "比较两份 CSV 的订单金额合计是多少？",
    "比较这两张 CSV 的订单金额合计是多少？",
    "对比这两个上传的文件的销售额",
])
def test_two_file_comparison_requires_confirmed_metric_and_compares_both(client, question):
    first = upload(client, "first.csv", b"category,amount\nA,10\nB,20\n")
    second = upload(client, "second.csv", b"category,amount\nA,100\nB,50\n")
    session = create_session(client, first["file_id"])
    sid = session["session_id"]
    assert client.post(f"/api/sessions/{sid}/files", json={"file_id": second["file_id"]}).status_code == 200
    with patch("datatalk.agent_planner._request") as model:
        first_response = client.post(f"/api/sessions/{sid}/questions", json={"question": question}).json()
        assert first_response["status"] == "clarification_required"
        assert first_response["id"] == "comparison_metric"
        choice = next(k for k, v in first_response["options"].items() if "amount" in v)
        simulate_restart()
        result = client.post(f"/api/sessions/{sid}/questions", json={
            "clarification_id": first_response["clarification_id"], "choice": choice,
        })
        assert result.status_code == 200, result.text
        data = result.json()
        assert data["status"] == "success"
        assert data["rows"] == [["第1份：first.csv", 30], ["第2份：second.csv", 150]]
        assert data["chart_type"] == "horizontalBar"
        assert len(data["sql"].split("SELECT")) == 3
        assert client.get(f"/api/sessions/{sid}").json()["messages"][0]["status"] == "success"
        model.assert_not_called()


def test_two_file_comparison_count_and_changed_associations(client):
    session_id, _, second_id, _ = two_file_session(client)
    first = client.post(f"/api/sessions/{session_id}/questions", json={"question": "比较两份文件"}).json()
    assert first["status"] == "clarification_required"
    result = client.post(f"/api/sessions/{session_id}/questions", json={
        "clarification_id": first["clarification_id"], "choice": "count",
    })
    assert result.status_code == 200, result.text
    assert [row[1] for row in result.json()["rows"]] == [12, 10]
    next_question = client.post(f"/api/sessions/{session_id}/questions", json={"question": "比较两份文件"}).json()
    assert client.delete(f"/api/sessions/{session_id}/files/{second_id}").status_code == 200
    rejected = client.post(f"/api/sessions/{session_id}/questions", json={
        "clarification_id": next_question["clarification_id"], "choice": "count",
    })
    assert rejected.status_code == 409


def test_application_duration_answers_question_and_survives_restart(client):
    first = upload(client, "first.csv", b"Name,Process,Duration\nTab A,Browser,1:30:00\nDoc,Editor,0:30:00\nTab B,Browser,0:30:00\n")
    second = upload(client, "second.csv", b"Name,Process,Duration\nTab C,Browser,1:00:00\nMusic,Player,2:00:00\n")
    sid = create_session(client, first["file_id"])["session_id"]
    client.post(f"/api/sessions/{sid}/files", json={"file_id": second["file_id"]}).raise_for_status()
    question = "分析两份文件的各应用使用时间给我两个月各应用的统计时间图，告诉我可能是什么原因导致时间变化"
    with patch("datatalk.agent_planner._request") as model:
        clarification = client.post(f"/api/sessions/{sid}/questions", json={"question": question}).json()
        assert clarification["id"] == "application_duration_scope"
        assert "count" not in clarification["options"]
        assert "process" in clarification["options"]
        simulate_restart()
        response = client.post(f"/api/sessions/{sid}/questions", json={
            "clarification_id": clarification["clarification_id"], "choice": "process"})
        assert response.status_code == 200, response.text
        result = response.json()
        assert {r[0]: r[1:] for r in result["rows"]} == {
            "Browser": [2.0, 1.0, -1.0], "Player": [0.0, 2.0, 2.0], "Editor": [0.5, 0.0, -0.5]}
        chart = result["chart"]
        assert chart["kind"] == "difference"
        assert chart["categories"] == ["Player", "Browser", "Editor"]
        assert [round(value, 2) for value in chart["difference"]["values"]] == [2.0, -1.0, -0.5]
        assert "完整结果见数据表" in chart["note"]
        assert result["chart_type"] == "difference"
        assert "不能证明原因" in result["message"]
        assert "2.50" in result["summary"] and "3.00" in result["summary"]
        assert result["sql"] == ""
        saved = client.get(f"/api/sessions/{sid}").json()["messages"][0]["result"]
        assert saved["summary"] == result["summary"]
        model.assert_not_called()


def test_application_duration_rejects_invalid_data_and_unsupported_filters(client):
    first = upload(client, "first.csv", b"Name,Duration\nBrowser,1:00:00\n")
    second = upload(client, "second.csv", b"Name,Duration\nBrowser,unknown\n")
    sid = create_session(client, first["file_id"])["session_id"]
    client.post(f"/api/sessions/{sid}/files", json={"file_id": second["file_id"]}).raise_for_status()
    rejected = client.post(f"/api/sessions/{sid}/questions", json={"question": "比较两份文件每天各应用使用时长"}).json()
    assert rejected["status"] == "error"
    clarification = client.post(f"/api/sessions/{sid}/questions", json={"question": "比较两份文件各应用使用时长"}).json()
    response = client.post(f"/api/sessions/{sid}/questions", json={"clarification_id": clarification["clarification_id"], "choice": "name"})
    assert response.status_code == 400
    assert "时:分:秒" in response.json()["message"]


def test_ambiguous_second_reference_requires_clarification(client):
    session_id, _, _, _ = two_file_session(client)
    with patch("datatalk.agent_planner._request") as model:
        data = client.post(f"/api/sessions/{session_id}/questions", json={"question": "第二份的销售额是多少？"}).json()
    assert data["status"] == "error"
    assert "无法确定" in data["message"]
    model.assert_not_called()


def test_comparison_without_second_file_requests_upload(client):
    first = upload(client, "first.csv", b"category,amount\nA,10\n")
    sid = create_session(client, first["file_id"])["session_id"]
    with patch("datatalk.agent_planner._request") as model:
        result = client.post(f"/api/sessions/{sid}/questions", json={"question": "比较两张表"}).json()
    assert result["status"] == "error"
    assert "第二份数据表" in result["message"]
    model.assert_not_called()


def test_comparison_only_offers_shared_numeric_fields_and_checks_missing_file(client):
    first = upload(client, "same.csv", b"amount,other\n10,3\n")
    second = upload(client, "same.csv", b"amount,other\n20,text\n")
    sid = create_session(client, first["file_id"])["session_id"]
    client.post(f"/api/sessions/{sid}/files", json={"file_id": second["file_id"]}).raise_for_status()
    clarify = client.post(f"/api/sessions/{sid}/questions", json={"question": "比较两张表"}).json()
    assert clarify["status"] == "clarification_required"
    assert any("amount" in v for v in clarify["options"].values())
    assert not any("other" in v for v in clarify["options"].values())
    path = history.default_data_dir() / "files" / f"{second['file_id']}.csv"
    path.unlink()
    result = client.post(f"/api/sessions/{sid}/questions", json={"clarification_id": clarify["clarification_id"], "choice": "count"})
    assert result.status_code == 404
    assert "rows" not in result.json()


def test_two_file_session_still_runs_normal_single_table_question(client):
    session_id, first_id, second_id, _ = two_file_session(client)
    with patch("datatalk.agent_planner._request", return_value=SALES_PLAN) as model:
        response = client.post(
            f"/api/sessions/{session_id}/questions",
            json={"question": SALES_QUESTION},
        )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "success"
    assert data["rows"] == SALES_ROWS
    assert data["source"] == "sample_sales.csv"
    assert model.call_count == 1
    detail = client.get(f"/api/sessions/{session_id}").json()
    assert detail["messages"][0]["status"] == "success"


def test_two_file_session_allows_single_table_comparison_question(client):
    session_id, first_id, second_id, _ = two_file_session(client)
    question = "比较已完成和已取消订单的订单金额"
    with patch("datatalk.agent_planner._request", return_value=STATUS_COMPARE_PLAN) as model:
        response = client.post(
            f"/api/sessions/{session_id}/questions",
            json={"question": question},
        )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "success"
    assert data["source"] == "sample_sales.csv"
    assert data["rows"] == [["已完成", 1432], ["已取消", 215]]
    assert model.call_count == 1


def test_two_file_session_can_target_second_file_by_ordinal(client):
    session_id, first_id, second_id, _ = two_file_session(client)
    second_plan = {
        "status": "ready",
        "steps": [
            {"tool": "aggregate", "arguments": {
                "measure": "应用", "operation": "count",
                "group_by": ["应用"], "measure_kind": "other",
            }},
        ],
    }
    with patch("datatalk.agent_planner._request", return_value=second_plan) as model:
        response = client.post(
            f"/api/sessions/{session_id}/questions",
            json={"question": "第二份 CSV 的各应用记录数是多少？"},
        )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "success"
    assert data["source"] == "sample_time.csv"
    assert model.call_count == 1
    detail = client.get(f"/api/sessions/{session_id}").json()
    assert detail["messages"][0]["status"] == "success"


def test_session_detail_plan_and_day_grain_guard_use_the_original_question(client):
    content = (
        "日期,城市,温度\n"
        "2026-01-01,甲,10\n"
        "2026-01-01,甲,15\n"
        "2026-01-02,甲,20\n"
        "2026-01-03,甲,20\n"
    ).encode()
    file_id = upload(client, "weather.csv", content)["file_id"]
    session_id = create_session(client, file_id)["session_id"]
    simulate_restart()
    plan = {"status": "ready", "steps": [
        {"tool": "select", "arguments": {"fields": ["日期", "温度"]}},
        {"tool": "sort", "arguments": {"field": "温度", "direction": "desc"}},
        {"tool": "limit", "arguments": {"count": 10}},
    ]}
    with patch("datatalk.agent_planner._request", return_value=plan) as model:
        detail = client.post(
            f"/api/sessions/{session_id}/questions",
            json={"question": "温度最高的前10条记录"},
        )
        ambiguous = client.post(
            f"/api/sessions/{session_id}/questions",
            json={"question": "温度最高的2天"},
        )
    assert detail.status_code == 200, detail.text
    assert detail.json()["rows"] == [
        ["2026-01-02", 20],
        ["2026-01-03", 20],
        ["2026-01-01", 15],
        ["2026-01-01", 10],
    ]
    assert ambiguous.status_code == 400
    assert ambiguous.json()["code"] == "NOT_ANALYZABLE"
    assert "同一天多条记录" in ambiguous.json()["message"]
    assert model.call_count == 2
