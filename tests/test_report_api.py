"""HTTP and persistence checks for saved analysis reports."""

from fastapi.testclient import TestClient

from datatalk import history
from datatalk.app import app


ITEM = {
    "question": "按月统计已完成订单销售额",
    "source": "sample_sales.csv",
    "sheet": None,
    "summary": "按订单日期（按月）分组，统计订单金额合计；筛选匹配 10 条记录，生成 4 行结果。",
    "filters": ["订单状态 eq 已完成"],
    "columns": ["订单日期", "value"],
    "rows": [["2026-01-01", 248], ["2026-02-01", 540]],
    "chart_type": "line",
    "warnings": [],
    "sql": "SELECT 1",
}


def test_report_create_list_read_delete_and_restart():
    with TestClient(app) as client:
        created = client.post("/api/reports", json={"title": "  M2 销售报告  ", "items": [ITEM]})
        assert created.status_code == 200, created.text
        report = created.json()
        assert report["title"] == "M2 销售报告"
        assert report["item_count"] == 1
        assert report["items"] == [ITEM]

        listed = client.get("/api/reports")
        assert listed.status_code == 200
        assert listed.json()["reports"] == [{
            "report_id": report["report_id"],
            "title": "M2 销售报告",
            "item_count": 1,
            "created_at": report["created_at"],
            "updated_at": report["updated_at"],
        }]

        history.reset_store()
        reopened = client.get(f"/api/reports/{report['report_id']}")
        assert reopened.status_code == 200
        assert reopened.json()["items"] == [ITEM]

        deleted = client.delete(f"/api/reports/{report['report_id']}")
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True
        assert client.get(f"/api/reports/{report['report_id']}").status_code == 404


def test_report_rejects_empty_content_and_missing_report():
    with TestClient(app) as client:
        assert client.post("/api/reports", json={"title": " ", "items": [ITEM]}).status_code == 400
        assert client.post("/api/reports", json={"title": "报告", "items": []}).status_code == 422
        assert client.get("/api/reports/not-found").status_code == 404
