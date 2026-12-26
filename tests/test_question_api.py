from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from datatalk.app import app
from datatalk.data_service import normalize_filter_literals
from datatalk.question_api import _pending
from datatalk.sql_generator import GenerationError, ModelRefusal, ModelTimeout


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


@pytest.mark.parametrize("question,code,http_status", [
    ("DROP TABLE sales", "POLICY_DENIED", 403),
    ("DELETE FROM sales", "POLICY_DENIED", 403),
    ("预测明年 1 月的销售额是多少？", "OUT_OF_SCOPE", 200),
    ("各商品的利润率是多少？", "NO_SUCH_FIELD", 200),
    ("客户的复购率是多少？", "NO_SUCH_FIELD", 200),
    ("各商品当前的库存数量是多少？", "NO_SUCH_FIELD", 200),
    ("商品名称的平均值是多少？", "UNSUPPORTED_FIELD", 200),
])
def test_business_boundary_precedes_clarification_and_model(client, question, code, http_status):
    file_id = upload(client)
    with patch("datatalk.clarification.generate_sql") as model:
        result = client.post("/api/questions", json={"file_id": file_id, "question": question})
    assert result.status_code == http_status
    assert result.json()["status"] == "error"
    assert result.json()["code"] == code
    assert result.json()["message"]
    assert "rows" not in result.json()
    model.assert_not_called()


@pytest.mark.parametrize("error,code,http_status", [
    (ModelRefusal("NO_SUCH_FIELD", "缺少客户标识"), "NO_SUCH_FIELD", 200),
    (ModelRefusal("POLICY_DENIED", "不支持写入"), "POLICY_DENIED", 403),
    (ModelTimeout("timeout"), "TIMEOUT", 408),
    (GenerationError("offline"), "DEPENDENCY_UNAVAILABLE", 503),
])
def test_model_refusal_timeout_and_unavailability(client, error, code, http_status):
    file_id = upload(client)
    with patch("datatalk.clarification.generate_sql", side_effect=error):
        result = client.post("/api/questions", json={"file_id": file_id, "question": "订单有多少笔？"})
    assert result.status_code == http_status
    assert result.json()["code"] == code
    assert "rows" not in result.json()
    if isinstance(error, ModelRefusal):
        assert result.json()["message"] == str(error)


def test_precheck_uses_actual_schema(client):
    data = "商品名称,利润率,订单金额\n茶,0.2,100\n".encode("utf-8")
    uploaded = client.post("/api/files", files={"file": ("profit.csv", data, "text/csv")}).json()
    sql = 'SELECT "商品名称", AVG("利润率") FROM sales GROUP BY "商品名称"'
    with patch("datatalk.clarification.generate_sql", return_value=response_sql(sql)):
        result = client.post("/api/questions", json={"file_id": uploaded["file_id"], "question": "各商品的利润率是多少？"})
    assert result.json()["status"] == "success"


def test_region_and_category_alias_literals_are_normalized(client):
    file_id = upload(client)
    region_sql = '''SELECT SUM("订单金额") FROM sales
        WHERE "销售地区" = '华东地区' AND "订单状态" = '已完成' '''
    category_sql = '''SELECT COUNT(*) FROM sales
        WHERE "商品类别" = '食品类别' AND "订单状态" = '已完成' '''
    with patch("datatalk.clarification.generate_sql", return_value=response_sql(region_sql)):
        region = client.post("/api/questions", json={
            "file_id": file_id,
            "question": "华东地区已完成订单的销售额是多少？",
        })
    assert region.status_code == 200
    assert region.json()["rows"] == [[370]]
    assert "'华东'" in region.json()["sql"]
    with patch("datatalk.clarification.generate_sql", return_value=response_sql(category_sql)):
        category = client.post("/api/questions", json={
            "file_id": file_id,
            "question": "食品类别下有多少笔已完成订单？",
        })
    assert category.status_code == 200
    assert category.json()["rows"] == [[4]]
    assert "'食品'" in category.json()["sql"]


def test_alias_normalization_preserves_an_existing_literal(client):
    path = Path(__file__).resolve().parents[1] / "data" / "sales_edge_cases.csv"
    uploaded = client.post("/api/files", files={"file": (path.name, path.read_bytes(), "text/csv")}).json()
    sql = '''SELECT COUNT(*) FROM sales WHERE "销售地区" = '华东地区' '''
    normalized = normalize_filter_literals(uploaded["file_id"], sql)
    assert "'华东地区'" in normalized
