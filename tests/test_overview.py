"""Overview guidance uses schema and existing aggregates, never a model or row samples."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from datatalk.app import app
from datatalk.overview import suggested_questions

DATA = Path(__file__).resolve().parents[1] / "data"
ENGLISH = (b"studentID,Class,exam_score,examDate,mystery\n"
           b"1301,PrivateClass,80,2026-01-10,PrivateNote\n"
           b"1302,PrivateClass,,2026-02-10,OtherNote\n")


@pytest.fixture
def client(monkeypatch):
    def no_model(*args, **kwargs):
        pytest.fail("overview must stay local")
    monkeypatch.setattr("datatalk.session_api.load_config", no_model)
    monkeypatch.setattr("datatalk.agent_planner._request", no_model)
    with TestClient(app) as c:
        yield c


def upload(client, content):
    response = client.post("/api/files", files={"file": ("sample.csv", content)})
    assert response.status_code == 200, response.text
    return response.json()


def test_english_overview_and_dialog_agree(client):
    file = upload(client, ENGLISH)
    body = {"file_id": file["file_id"]}
    result = client.post("/api/files/overview", json=body).json()
    assert result["session_id"] is None
    assert not client.get("/api/sessions").json()["sessions"]
    assert [f["label_zh"] for f in result["fields"]] == ["学生编号", "班级", "考试成绩", "考试日期", None]
    assert result["fields"][0]["role"] == "identifier"
    assert result["fields"][0]["type"] == "number"
    assert result["fields"][-1]["role"] == "text"
    assert all(f["description"] for f in result["fields"])
    for fact in ("学生成绩", "2026-01-10", "2026-02-10", "缺失 1 行"):
        assert fact in result["summary"]
    assert result["suggested_questions"] == file["suggested_questions"]
    assert "Class" in file["suggested_questions"][0] and "exam_score" in file["suggested_questions"][0]
    assert "studentID的最大值" not in str(result)
    assert "PrivateClass" not in str(result) and "PrivateNote" not in str(result)
    sid = client.post("/api/sessions", json=body).json()["session_id"]
    url = f"/api/sessions/{sid}"
    assert client.get(url).json()["file"]["suggested_questions"] == file["suggested_questions"]
    api = client.post(url + "/analysis/overview", json=body).json()
    chat = client.post(url + "/questions", json={"question": "查看数据概览"}).json()
    for key in ("fields", "summary", "suggested_questions"):
        assert api[key] == result[key] == chat[key]
    assert chat["rows"][0][-2] == "学生编号"
    assert chat["rows"][0][0] == "studentID"


@pytest.mark.parametrize("filename,topic,dimension,measure", [
    ("sample_sales.csv", "销售订单", "商品类别", "订单金额"),
    ("sample_student_scores.csv", "学生成绩", "班级", "成绩"),
    ("sample_library_loans.csv", "图书借阅", "读者类型", "借阅天数"),
    ("sample_exercise.csv", "运动记录", "运动类型", "运动时长分钟"),
    ("time_stats_duration.csv", "应用使用记录", "应用", "使用时长"),
    ("sample_time.csv", "应用使用记录", "应用", "使用时长"),
])
def test_recommendations_fit_each_schema(client, filename, topic, dimension, measure):
    file = upload(client, (DATA / filename).read_bytes())
    result = client.post("/api/files/overview", json={"file_id": file["file_id"]}).json()
    assert topic in result["summary"]
    first = file["suggested_questions"][0]
    assert dimension in first and measure in first
    if topic != "销售订单":
        assert "订单" not in str(file["suggested_questions"])


def test_switched_file_and_history_do_not_leak(client):
    first = upload(client, ENGLISH)
    body = {"file_id": first["file_id"]}
    sid = client.post("/api/sessions", json=body).json()["session_id"]
    second = upload(client, (DATA / "sample_sales.csv").read_bytes())
    assert client.post("/api/files/overview", json=body).status_code == 404
    url = f"/api/sessions/{sid}"
    second_id = {"file_id": second["file_id"]}
    assert client.post(url + "/analysis/overview", json=second_id).status_code == 409
    files = client.post(url + "/files", json=second_id).json()["files"]
    assert [f["suggested_questions"] for f in files] == [
        first["suggested_questions"], second["suggested_questions"]]
    question = next(q for q in second["suggested_questions"] if "逐月" in q)
    result = client.post(url + "/questions", json={**second_id, "question": question}).json()
    assert result["status"] == "success", result
    assert result["scope"]["measure"] == "订单金额"
    assert result["scope"]["month_field"] == "订单日期"
    assert sum(row[-1] for row in result["rows"]) == 1647


def test_unfamiliar_and_identifier_only_tables(client):
    file = upload(client, b"ticket_id,unknown_code\n1,11\n2,22\n")
    result = client.post("/api/files/overview", json={"file_id": file["file_id"]}).json()
    assert "推测" not in result["summary"]
    assert all(f["label_zh"] is None for f in result["fields"])
    assert file["suggested_questions"] == ["ticket_id有多少个不同的非空值？"]
    assert not any("订单" in q for q in suggested_questions([{"name": "mystery", "type": "string"}]))


def test_duplicate_ids_and_english_sales_fields(client):
    file = upload(client, b"Order ID,productCategory,total_amount,orderStatus\n7,A,2.5,X\n7,B,5,Y\n")
    result = client.post("/api/files/overview", json={"file_id": file["file_id"]}).json()
    assert "销售订单" in result["summary"] and "订单状态" in result["summary"]
    assert "1 条重复" in result["fields"][0]["description"]
    assert result["duplicate_count"] == 0
    assert "productCategory" in file["suggested_questions"][0]
    assert "total_amount" in file["suggested_questions"][0]
