import csv
from io import StringIO
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from datatalk.app import app


@pytest.fixture
def client():
    with TestClient(app) as instance:
        yield instance


def upload(client, rows):
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["日期", "金额", "类别"])
    writer.writerows(rows)
    result = client.post("/api/files", files={"file": ("monthly.csv", output.getvalue().encode("utf-8"), "text/csv")})
    assert result.status_code == 200, result.text
    return result.json()["file_id"]


def rows(count=8):
    return [(f"2024-{month:02d}-01", month, "示例") for month in range(1, count + 1)] + [
        (f"2024-{month:02d}-15", month * 2, "示例") for month in range(1, count + 1)
    ]


def payload(file_id):
    return {
        "file_id": file_id, "date_field": "日期", "value_field": "金额", "aggregation": "sum",
        "periods": 2, "method": "naive",
        "confirmed": {"complete_months": True, "consistent_units": True, "all_rows": True},
    }


def test_monthly_forecast_returns_independently_checkable_results_without_history(client):
    file_id = upload(client, rows())
    before = client.get("/api/sessions").json()
    with patch("datatalk.agent_planner._request") as model:
        response = client.post("/api/forecasts/monthly", json=payload(file_id))
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "success"
    assert data["source"] == "monthly.csv" and data["scope"] == "all_rows"
    assert data["monthly_series"] == [
        {"month": f"2024-{m:02d}", "value": m * 3, "row_count": 2} for m in range(1, 9)
    ]
    assert data["forecast"]["forecast"] == [
        {"month": "2024-09", "value": 24}, {"month": "2024-10", "value": 24}
    ]
    assert data["forecast"]["backtest"]["naive"]["mae"] == 3
    assert client.get("/api/sessions").json() == before
    model.assert_not_called()


def test_average_scope_and_explicit_method(client):
    request = payload(upload(client, rows()))
    request.update({"aggregation": "avg", "method": "moving_average", "periods": 1})
    result = client.post("/api/forecasts/monthly", json=request)
    assert result.status_code == 200
    data = result.json()
    assert data["monthly_series"][-1]["value"] == 12
    assert data["forecast"]["selected_method"] == "moving_average"
    assert data["forecast"]["forecast"][0]["value"] == pytest.approx(10.5)


@pytest.mark.parametrize("key", ["complete_months", "consistent_units", "all_rows"])
def test_confirmation_must_be_explicit_and_true(client, key):
    request = payload(upload(client, rows()))
    request["confirmed"][key] = False
    with patch("datatalk.forecast_api.forecast_csv_monthly") as forecast:
        result = client.post("/api/forecasts/monthly", json=request)
    assert result.status_code == 400
    assert result.json()["code"] == "INVALID_ARGUMENT"
    forecast.assert_not_called()
    request["confirmed"][key] = "true"
    assert client.post("/api/forecasts/monthly", json=request).status_code == 422
    del request["confirmed"][key]
    assert client.post("/api/forecasts/monthly", json=request).status_code == 422


@pytest.mark.parametrize("change", [
    {"periods": 0}, {"periods": 7}, {"periods": True}, {"periods": "3"},
    {"method": "invalid"}, {"aggregation": "count"}, {"window": 0},
    {"file_id": ""}, {"sql": "SELECT 1"}, {"confirmed": {"complete_months": True, "consistent_units": True, "all_rows": True, "extra": True}},
])
def test_rejects_invalid_or_extra_request_fields(client, change):
    request = payload(upload(client, rows()))
    request.update(change)
    with patch("datatalk.forecast_api.forecast_csv_monthly") as forecast:
        result = client.post("/api/forecasts/monthly", json=request)
    assert result.status_code == 422
    forecast.assert_not_called()


def test_missing_month_and_insufficient_history_return_clear_errors(client):
    missing_rows = [row for row in rows(9) if not row[0].startswith("2024-04")]
    result = client.post("/api/forecasts/monthly", json=payload(upload(client, missing_rows)))
    assert result.status_code == 400 and "连续" in result.json()["message"]
    result = client.post("/api/forecasts/monthly", json=payload(upload(client, rows(7))))
    assert result.status_code == 400 and "至少需要 8" in result.json()["message"]


def test_field_errors_missing_values_and_expired_file(client):
    file_id = upload(client, rows())
    request = payload(file_id)
    request["date_field"] = "不存在"
    result = client.post("/api/forecasts/monthly", json=request)
    assert result.status_code == 400 and result.json()["code"] == "NO_SUCH_FIELD"
    request["date_field"] = "类别"
    result = client.post("/api/forecasts/monthly", json=request)
    assert result.status_code == 400 and result.json()["code"] == "UNSUPPORTED_FIELD"
    request = payload(upload(client, rows() + [("2024-03-20", "", "示例")]))
    result = client.post("/api/forecasts/monthly", json=request)
    assert result.status_code == 400 and "空值" in result.json()["message"]
    result = client.post("/api/forecasts/monthly", json=payload(file_id))
    assert result.status_code == 404 and "失效" in result.json()["message"]
