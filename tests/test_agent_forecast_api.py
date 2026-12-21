import csv
from io import StringIO
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from datatalk import agent_api
from datatalk.app import app
from datatalk.forecast_data import forecast_csv_monthly


@pytest.fixture
def client():
    agent_api._pending.clear()
    with TestClient(app) as instance:
        yield instance
    agent_api._pending.clear()


def upload(client, rows):
    buffer = StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(["日期", "金额", "类别"])
    writer.writerows(rows)
    response = client.post("/api/files", files={"file": ("monthly.csv", buffer.getvalue().encode(), "text/csv")})
    assert response.status_code == 200, response.text
    return response.json()["file_id"]


def rows(count=8):
    return [(f"2024-{m:02d}-01", 3 * m, "样例") for m in range(1, count + 1)]


def start(client, file_id, question="预测未来三个月的销售额"):
    response = client.post("/api/agent/questions", json={"file_id": file_id, "question": question})
    assert response.status_code == 200, response.text
    return response.json()


def choose(client, file_id, current, choice):
    return client.post("/api/agent/questions", json={
        "file_id": file_id, "session_id": current["session_id"],
        "clarification_id": current["clarification_id"], "choice": choice,
    })


def advance_to_final_confirmation(client, file_id, current):
    for expected, choice in [
        ("forecast_scope", "all_rows"), ("forecast_date", "field_0"),
        ("forecast_value", "field_1"), ("forecast_aggregation", "sum"),
        ("forecast_periods", "3"), ("forecast_method", "naive"),
    ]:
        assert current["status"] == "clarification_required" and current["id"] == expected
        response = choose(client, file_id, current, choice)
        assert response.status_code == 200, response.text
        current = response.json()
    assert current["id"] == "forecast_data_confirmation"
    return current


def test_forecast_requires_confirmation_and_returns_real_values_without_model_or_history(client):
    file_id = upload(client, rows())
    before = client.get("/api/sessions").json()
    with patch("datatalk.agent_planner._request") as model, patch(
        "datatalk.agent_forecast.forecast_csv_monthly", wraps=forecast_csv_monthly
    ) as forecast:
        current = start(client, file_id)
        assert "pending_plan" not in current
        current = advance_to_final_confirmation(client, file_id, current)
        forecast.assert_not_called()
        response = choose(client, file_id, current, "confirmed")
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["status"] == "success" and data["result_type"] == "monthly_forecast"
        assert [p["value"] for p in data["monthly_series"]] == [3, 6, 9, 12, 15, 18, 21, 24]
        assert data["forecast"]["forecast"] == [
            {"month": "2024-09", "value": 24}, {"month": "2024-10", "value": 24},
            {"month": "2024-11", "value": 24},
        ]
        assert data["forecast"]["backtest"]["naive"]["mae"] == 3
        assert data["clarifications"]["scope"] == "all_rows"
        assert data["clarifications"]["complete_months_and_units"] is True
        assert data["source"] == "monthly.csv"
        forecast.assert_called_once()
        model.assert_not_called()
    assert client.get("/api/sessions").json() == before
    assert not agent_api._pending


@pytest.mark.parametrize("step", ["forecast_scope", "forecast_data_confirmation"])
def test_cancel_never_executes_forecast(client, step):
    file_id = upload(client, rows())
    current = start(client, file_id)
    if step == "forecast_data_confirmation":
        current = advance_to_final_confirmation(client, file_id, current)
    with patch("datatalk.agent_forecast.forecast_csv_monthly") as forecast:
        response = choose(client, file_id, current, "cancel")
    assert response.status_code == 200
    assert response.json()["status"] == "error"
    assert response.json()["code"] == "OUT_OF_SCOPE"
    forecast.assert_not_called()


def test_options_bind_session_file_and_original_question_and_are_single_use(client):
    file_id = upload(client, rows())
    current = start(client, file_id)
    token = current["clarification_id"]
    wrong = client.post("/api/agent/questions", json={"file_id": file_id, "session_id": "wrong", "clarification_id": token, "choice": "all_rows"})
    assert wrong.status_code == 400
    wrong_question = client.post("/api/agent/questions", json={"file_id": file_id, "session_id": current["session_id"], "question": "另一个问题", "clarification_id": token, "choice": "all_rows"})
    assert wrong_question.status_code == 400
    bad_choice = choose(client, file_id, current, "untrusted")
    assert bad_choice.status_code == 400
    assert choose(client, file_id, current, "all_rows").status_code == 200
    assert choose(client, file_id, current, "all_rows").status_code == 400


@pytest.mark.parametrize("missing", ["missing_month", "insufficient"])
def test_missing_month_or_insufficient_data_fails_without_fabricated_result(client, missing):
    data = rows(9 if missing == "missing_month" else 7)
    if missing == "missing_month":
        data = [row for row in data if not row[0].startswith("2024-04")]
    file_id = upload(client, data)
    last = advance_to_final_confirmation(client, file_id, start(client, file_id))
    response = choose(client, file_id, last, "confirmed")
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_ARGUMENT"
    expected = "连续" if missing == "missing_month" else "至少需要 8"
    assert expected in response.json()["message"]
    assert "forecast" not in response.json()


def test_replaced_file_invalidates_forecast_clarification(client):
    file_id = upload(client, rows())
    current = start(client, file_id)
    upload(client, rows())
    response = choose(client, file_id, current, "all_rows")
    assert response.status_code == 404


def test_filtered_request_is_warned_before_the_user_can_choose_to_cancel(client):
    file_id = upload(client, rows())
    current = start(client, file_id, "预测只属于华东地区的销售额")
    assert current["id"] == "forecast_scope"
    assert "不支持筛选" in current["question"]
    assert "取消" in current["question"]
    with patch("datatalk.agent_forecast.forecast_csv_monthly") as forecast:
        result = choose(client, file_id, current, "cancel")
    assert result.json()["status"] == "error"
    forecast.assert_not_called()


def test_forecast_does_not_require_a_model_configuration(client):
    file_id = upload(client, rows())
    with patch("datatalk.agent_api.load_config", side_effect=AssertionError("unexpected model config")):
        last = advance_to_final_confirmation(client, file_id, start(client, file_id))
        response = choose(client, file_id, last, "confirmed")
    assert response.status_code == 200 and response.json()["status"] == "success"


def test_missing_required_date_or_numeric_fields_cannot_be_confirmed(client):
    file_id = upload(client, [("非日期", "非数字", "样例")])
    current = start(client, file_id)
    with patch("datatalk.agent_forecast.forecast_csv_monthly") as forecast:
        response = choose(client, file_id, current, "all_rows")
    assert response.status_code == 400
    assert response.json()["code"] == "UNSUPPORTED_FIELD"
    forecast.assert_not_called()


def test_forecast_clarification_expiry_prevents_execution(client):
    file_id = upload(client, rows())
    with patch("datatalk.agent_api.monotonic", return_value=100):
        current = start(client, file_id)
    with patch("datatalk.agent_api.monotonic", return_value=100 + agent_api._TTL + 1), patch(
        "datatalk.agent_forecast.forecast_csv_monthly"
    ) as forecast:
        response = choose(client, file_id, current, "all_rows")
    assert response.status_code == 400
    assert "失效" in response.json()["message"]
    forecast.assert_not_called()


def test_forecast_respects_confirmed_average_period_and_moving_average(client):
    file_id = upload(client, rows())
    current = start(client, file_id)
    for expected, choice in [
        ("forecast_scope", "all_rows"), ("forecast_date", "field_0"),
        ("forecast_value", "field_1"), ("forecast_aggregation", "avg"),
        ("forecast_periods", "2"), ("forecast_method", "moving_average"),
    ]:
        assert current["id"] == expected
        current = choose(client, file_id, current, choice).json()
    data = choose(client, file_id, current, "confirmed").json()
    assert data["status"] == "success"
    assert data["aggregation"] == "avg"
    assert data["forecast"]["selected_method"] == "moving_average"
    assert data["forecast"]["forecast"] == [
        {"month": "2024-09", "value": 21.0}, {"month": "2024-10", "value": 22.0},
    ]
