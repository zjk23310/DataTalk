"""B's integration checks. No cloud model or real customer data is used."""

import csv
import json
from pathlib import Path
from unittest.mock import patch

import duckdb
from fastapi.testclient import TestClient
import pytest

from datatalk import database
from datatalk.app import app
from datatalk.data_service import execute_query, get_schema, upload_csv
from datatalk.errors import DataError
from datatalk.ingestion import parse_csv
from datatalk.policy import PolicyWarden
from eval.run_eval import judge

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = (ROOT / "data/sample_sales.csv").read_bytes()


def read_cases(filename):
    with (ROOT / "eval" / filename).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


@pytest.fixture(scope="class")
def sales():
    with TestClient(app) as client:
        resp = client.post("/api/files", files={"file": ("sample_sales.csv", SAMPLE, "text/csv")})
        assert resp.status_code == 200
        return resp.json()["file_id"]


class TestSample:
    @pytest.mark.parametrize("case", read_cases("security_cases.csv"), ids=lambda r: r["id"])
    def test_security(self, case, sales):
        if case["expected"] == "deny":
            # Never send a negative case to an engine, even if the policy regresses.
            with patch.object(database, "_execute_checked") as engine:
                with pytest.raises(DataError) as err:
                    execute_query(sales, case["sql"])
                assert err.value.code == "POLICY_DENIED"
                engine.assert_not_called()
        else:
            assert case["expected"] == "allow"
            rows = execute_query(sales, case["sql"])["rows"]
            assert rows == {"S12": [[1432]], "S13": [["食品", 785], ["家居", 532], ["文具", 330]]}[case["id"]]

    @pytest.mark.parametrize("case", [r for r in read_cases("questions.csv") if r["expected_sql"]],
                             ids=lambda r: r["id"])
    def test_reference_sql(self, case, sales):
        result = execute_query(sales, case["expected_sql"])
        assert result["status"] == "success"
        assert result["source"] == "sample_sales.csv"
        json.dumps(result, allow_nan=False)
        passed, reason, _ = judge(case, result)
        assert passed, reason

    def test_empty_period(self, sales):
        result = execute_query(sales, """SELECT * FROM sales WHERE 订单日期 >= DATE '2026-05-01'""")
        assert result["rows"] == [] and "无数据" in result["message"]
        assert len(result["columns"]) == 8

    def test_error_is_sanitized_and_transaction_is_closed(self, sales):
        with pytest.raises(DataError) as err:
            execute_query(sales, 'SELECT CAST("商品名称" AS INT) FROM sales')
        assert err.value.code == "EXECUTION_ERROR"
        assert "咖啡豆" not in str(err.value)
        assert "rows" not in err.value.as_dict()
        assert execute_query(sales, "SELECT COUNT(*) FROM sales")["rows"] == [[12]]

    def test_timeout_then_recovery(self, sales, monkeypatch):
        with monkeypatch.context() as m:
            m.setattr(database, "TIMEOUT_SECONDS", 0.0)
            with pytest.raises(DataError) as err:
                execute_query(sales, "SELECT * FROM sales")
            assert err.value.code == "TIMEOUT"
        assert execute_query(sales, "SELECT COUNT(*) FROM sales")["rows"] == [[12]]

    def test_result_budget(self, sales, monkeypatch):
        monkeypatch.setattr(database, "MAX_RESULT_BYTES", 100)
        with pytest.raises(DataError) as err:
            execute_query(sales, "SELECT * FROM sales")
        assert err.value.code == "RESOURCE_EXCEEDED"

    def test_trend_and_date_serialization(self, sales):
        result = execute_query(sales, """SELECT date_trunc('month', 订单日期) AS 月份,
            MIN(订单日期), SUM(订单金额) FROM sales GROUP BY 1 ORDER BY 1 LIMIT 1""")
        assert result["rows"] == [["2026-01-01T00:00:00", "2026-01-05", 383]]


def test_duckdb_controls():
    db = database.open_database(parse_csv("sample.csv", SAMPLE))
    try:
        for key in ["enable_external_access", "python_enable_replacements",
                    "autoinstall_known_extensions", "autoload_known_extensions"]:
            assert db.execute("SELECT current_setting(?)", [key]).fetchone() == (False,)
        assert db.execute("SELECT current_setting('lock_configuration')").fetchone() == (True,)
        assert db.execute("SELECT current_setting('max_temp_directory_size')").fetchone()[0].startswith("0 ")
        assert db.execute("SELECT current_setting('threads')").fetchone() == (1,)
        assert db.execute("SELECT current_setting('memory_limit')").fetchone()[0].endswith("MiB")
        db.execute("BEGIN TRANSACTION READ ONLY")
        with pytest.raises(duckdb.Error):
            db.execute("CREATE TABLE scratch (test INTEGER)")
        db.execute("ROLLBACK")
    finally:
        db.close()


def test_small_database_budget_and_recovery(monkeypatch):
    # Exercise the engine's actual OOM path on a small in-memory dataset.
    monkeypatch.setitem(database._CONFIG, "memory_limit", "2MB")
    db = database.open_database(parse_csv("small.csv", b"v\n" + b"1\n" * 10000))
    try:
        with pytest.raises(DataError) as err:
            database.query(db, "SELECT DISTINCT v FROM sales", "small.csv")
        assert err.value.code == "RESOURCE_EXCEEDED"
        assert database.query(db, "SELECT COUNT(*) FROM sales", "small.csv")["rows"] == [[10000]]
    finally:
        db.close()


@pytest.mark.parametrize("sql", [
    "SELECT * FROM _orders",
    "SELECT * FROM main.sales",
    "SELECT * FROM sales; SELECT * FROM sales",
    "SELECT * FROM sales WHERE EXISTS (SELECT 1 FROM other_table)",
    "WITH t AS (SELECT * FROM other_table) SELECT * FROM sales",
    "SELECT current_setting('threads') FROM sales",
    "SELECT * FROM sales JOIN sales AS b ON TRUE",
    "SELECT * FROM sales WHERE",
    "SELECT " + "x" * 8192 + " FROM sales",
])
def test_reject_outside_subset(sql):
    with pytest.raises(DataError) as err:
        PolicyWarden.validate_sql(sql)
    assert err.value.code == "POLICY_DENIED"


def test_row_limit_without_silent_truncation():
    n = database.MAX_ROWS
    data = b"quantity\n" + b"1\n" * (n + 1)
    key = upload_csv("many.csv", data)["file_id"]
    assert len(execute_query(key, f"SELECT * FROM sales LIMIT {n}")["rows"]) == n
    with pytest.raises(DataError) as err:
        execute_query(key, "SELECT * FROM sales")
    assert err.value.code == "RESOURCE_EXCEEDED"


def test_roundtrip_nullable_and_quoted_identifiers():
    key = upload_csv("small.csv", '"a""b",订单金额,标记\n001,0.123456,茶\n002,0.000001,\n'.encode())["file_id"]
    assert get_schema(key).columns[1].type == "DECIMAL"
    assert execute_query(key, 'SELECT SUM(订单金额) FROM sales')["rows"] == [[0.123457]]
    assert execute_query(key, 'SELECT "a""b",标记 FROM sales ORDER BY 1')["rows"] == [["001", "茶"], ["002", None]]


def test_failed_import_keeps_previous_database_and_success_expires_it():
    old = upload_csv("old.csv", SAMPLE)["file_id"]
    with pytest.raises(DataError):
        upload_csv("bad.csv", b"value\n" + b"9" * 40 + b".5\n")
    assert execute_query(old, "SELECT COUNT(*) FROM sales")["rows"] == [[12]]
    upload_csv("new.csv", b"value\n42\n")
    with pytest.raises(DataError) as err:
        execute_query(old, "SELECT * FROM sales")
    assert err.value.http_status == 404
