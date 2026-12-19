from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from datatalk.app import app
from datatalk.question_api import _pending


@pytest.fixture
def client():
    _pending.clear()
    with TestClient(app) as client:
        yield client
    _pending.clear()


def upload(client):
    path = Path(__file__).resolve().parents[1] / "data" / "sample_sales.csv"
    response = client.post("/api/files", files={"file": (path.name, path.read_bytes(), "text/csv")})
    assert response.status_code == 200
    return response.json()["file_id"]


def response_sql(sql):
    return {"sql": sql, "message": ""}


def test_upload_question_and_real_duckdb_result(client):
    file_id = upload(client)
    sql = '''SELECT SUM("订单金额") AS "销售总额" FROM sales WHERE "订单状态" = '已完成' '''
    with patch("datatalk.clarification.generate_sql", return_value=response_sql(sql)) as model:
        result = client.post("/api/questions", json={"file_id": file_id, "question": "已完成订单的销售总额是多少？"})
    assert result.status_code == 200
    assert result.json()["status"] == "success"
    assert result.json()["rows"] == [[1432]]
    assert model.call_args.args[1].table_name == "sales"


def test_two_clarifications_correct_metric_and_token_lifecycle(client):
    file_id = upload(client)
    with patch("datatalk.clarification.generate_sql", return_value=response_sql(
        '''SELECT "商品名称", SUM("订单金额") FROM sales WHERE "订单状态" = '已完成' GROUP BY "商品名称"'''
    )) as model:
        first = client.post("/api/questions", json={"file_id": file_id, "question": "各商品的销量是多少？"}).json()
        assert first["id"] == "metric"
        token = first["clarification_id"]
        invalid = client.post("/api/questions", json={"file_id": file_id, "clarification_id": token, "choice": "bad"})
        assert invalid.status_code == 400
        second = client.post("/api/questions", json={"file_id": file_id, "clarification_id": token, "choice": "amount"}).json()
        assert second["id"] == "order_status"
        assert client.post("/api/questions", json={"file_id": file_id, "clarification_id": token, "choice": "amount"}).status_code == 400
        model.assert_not_called()
        final = client.post("/api/questions", json={"file_id": file_id,
                            "clarification_id": second["clarification_id"], "choice": "completed"})
        assert final.status_code == 200
        assert dict(final.json()["rows"])["咖啡豆"] == 560
        assert final.json()["clarifications"] == {"metric": "销售金额", "order_status": "仅已完成订单"}
        assert model.call_args.kwargs["clarifications"] == final.json()["clarifications"]


@pytest.mark.parametrize("sql", [
    '''SELECT "商品名称", SUM("销售数量") FROM sales WHERE "订单状态" = '已完成' GROUP BY "商品名称"''',
    '''SELECT "商品名称", SUM("订单金额") FROM sales GROUP BY "商品名称"''',
    '''SELECT "商品名称", SUM("订单金额") FROM sales WHERE "订单状态" = '已完成' OR 1=1 GROUP BY "商品名称"''',
])
def test_wrong_confirmed_metric_or_status_is_not_executed(client, sql):
    file_id = upload(client)
    first = client.post("/api/questions", json={"file_id": file_id, "question": "各商品的销量是多少？"}).json()
    second = client.post("/api/questions", json={"file_id": file_id, "clarification_id": first["clarification_id"], "choice": "amount"}).json()
    with patch("datatalk.clarification.generate_sql", return_value=response_sql(sql)), patch("datatalk.question_api.execute_query") as execute:
        result = client.post("/api/questions", json={"file_id": file_id, "clarification_id": second["clarification_id"], "choice": "completed"})
    assert result.status_code == 200
    assert result.json()["code"] == "NOT_ANALYZABLE"
    execute.assert_not_called()


def test_generated_write_is_rejected_and_expired_file_invalidates_token(client):
    file_id = upload(client)
    with patch("datatalk.clarification.generate_sql", return_value=response_sql("DROP TABLE sales")):
        response = client.post("/api/questions", json={"file_id": file_id, "question": "订单有多少笔？"})
    assert response.json()["code"] == "POLICY_DENIED"
    token = client.post("/api/questions", json={"file_id": file_id, "question": "销量是多少？"}).json()["clarification_id"]
    upload(client)
    response = client.post("/api/questions", json={"file_id": file_id, "clarification_id": token, "choice": "amount"})
    assert response.status_code == 404


def test_all_orders_rejects_status_filter(client):
    file_id = upload(client)
    first = client.post("/api/questions", json={"file_id": file_id, "question": "各类别的销售额是多少？"}).json()
    sql = '''SELECT "商品类别", SUM("订单金额") FROM sales WHERE "订单状态" = '已完成' GROUP BY "商品类别"'''
    with patch("datatalk.clarification.generate_sql", return_value=response_sql(sql)), patch("datatalk.question_api.execute_query") as execute:
        result = client.post("/api/questions", json={"file_id": file_id, "clarification_id": first["clarification_id"], "choice": "all"})
    assert result.status_code == 200
    assert result.json()["code"] == "NOT_ANALYZABLE"
    execute.assert_not_called()


def test_token_cannot_be_reused_for_different_question(client):
    file_id = upload(client)
    first = client.post("/api/questions", json={"file_id": file_id, "question": "销量是多少？"}).json()
    token = first["clarification_id"]
    bad = client.post("/api/questions", json={"file_id": file_id, "question": "其他问题", "clarification_id": token, "choice": "amount"})
    assert bad.status_code == 400
    good = client.post("/api/questions", json={"file_id": file_id, "clarification_id": token, "choice": "amount"})
    assert good.json()["id"] == "order_status"
