"""Exercise the real multipart endpoint, A's schema interface and D's fixtures."""

from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from datatalk.app import app
from datatalk.clarification import next_clarification
from datatalk.data_service import get_schema
from datatalk.errors import DataError
from datatalk.ingestion import MAX_FILE_BYTES
from datatalk.sql_generator import SAMPLE_SALES_SCHEMA

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = (ROOT / "data/sample_sales.csv").read_bytes()
FIXTURES = ROOT / "eval/fixtures"


class UploadTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def upload(self, content=SAMPLE, filename="sample_sales.csv"):
        return self.client.post("/api/files", files={"file": (filename, content, "text/csv")})

    def assert_invalid(self, response, reason=""):
        self.assertEqual(response.status_code, 400, response.text)
        data = response.json()
        self.assertEqual(data["code"], "INVALID_ARGUMENT")
        self.assertEqual(data["status"], "error")
        self.assertIn(reason, data["message"])
        self.assertNotIn("rows", data)

    def test_sample_matches_a_schema_and_clarification(self):
        response = self.upload()
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["row_count"], 12)
        self.assertEqual(len(data["columns"]), 8)
        self.assertEqual(data["columns"][1], {"name": "订单日期", "type": "date"})
        self.assertEqual(data["columns"][6], {"name": "订单金额", "type": "number"})
        self.assertEqual(data["warnings"], [])
        self.assertNotIn("咖啡豆", response.text)
        schema = get_schema(data["file_id"])
        self.assertEqual(schema, SAMPLE_SALES_SCHEMA)
        self.assertEqual(next_clarification("销量是多少？", schema)["id"], "metric")

    def test_bad_fixtures(self):
        for name, reason in [("empty", "文件为空"), ("no_header", "缺少表头"),
                             ("dup_columns", "列名重复")]:
            with self.subTest(name=name):
                self.assert_invalid(self.upload((FIXTURES / (name + ".csv")).read_bytes()), reason)

    def test_missing_columns_are_not_fabricated_or_warned_as_sales(self):
        data = self.upload((FIXTURES / "missing_column.csv").read_bytes()).json()
        self.assertEqual(data["warnings"], [])
        schema = get_schema(data["file_id"])
        self.assertEqual(len(schema.columns), 4)
        self.assertIsNone(next_clarification("销售额是多少？", schema))

    def test_gbk(self):
        data = self.upload((FIXTURES / "gbk_encoding.csv").read_bytes()).json()
        self.assertIn("GBK", data["warnings"][0])
        self.assertEqual(data["columns"][0]["name"], "订单编号")

    def test_csv_dialect_and_inference(self):
        content = '\ufeff订单编号,日期,数量,金额,品名,备注\r\n001,2026-02-28,3,1.5,"a,b","两\n行"\r\n002,2026-04-01,4,2,茶,\r\n'
        data = self.upload(content.encode(), "订单.CSV").json()
        self.assertEqual(data["row_count"], 2)
        columns = get_schema(data["file_id"]).columns
        self.assertEqual([c.type for c in columns],
                         ["VARCHAR", "DATE", "INTEGER", "DECIMAL", "VARCHAR", "VARCHAR"])

    def test_replacement_and_failure(self):
        first = self.upload().json()["file_id"]
        self.assert_invalid(self.upload(b""))
        self.assertEqual(get_schema(first), SAMPLE_SALES_SCHEMA)
        second = self.upload(b"code,value\n0002,1\n0003,text\n").json()["file_id"]
        self.assertNotEqual(first, second)
        self.assertEqual([c.type for c in get_schema(second).columns], ["VARCHAR", "VARCHAR"])
        for key in (first, "unknown"):
            with self.assertRaises(DataError) as caught:
                get_schema(key)
            self.assertEqual(caught.exception.code, "INVALID_ARGUMENT")

    def test_invalid_csv(self):
        for bad in [b"\x00data", b"\xff", b"A,a\n1,2", b"A,\n1,2", b"a,b\n1",
                    b"a,b\n", b'a,b\n"1,2', b"a,b\n,", b"a;b\n1;2"]:
            with self.subTest(content=bad):
                self.assert_invalid(self.upload(bad))
        self.assert_invalid(self.upload(SAMPLE, "orders.xlsx"))

    def test_multipart_contract(self):
        file = ("orders.csv", SAMPLE, "text/csv")
        for files in ({"other": file}, [("file", file), ("file", file)]):
            self.assert_invalid(self.client.post("/api/files", files=files))
        self.assert_invalid(self.client.post("/api/files", json={"file": "bad"}))
        self.assert_invalid(self.client.post("/api/files", content=b"",
                            headers={"content-type": "multipart/form-data"}))

    def test_size_boundary_and_http_overhead(self):
        header = b"note\n"
        line = b"x" * 1023 + b"\n"
        exact = header + line * (MAX_FILE_BYTES // 1024 - 1) + line[len(header):]
        self.assertEqual(len(exact), MAX_FILE_BYTES)
        self.assertEqual(self.upload(exact).status_code, 200)
        for extra in [1, 65536]:
            response = self.upload(exact + b"x" * extra)
            self.assertEqual(response.status_code, 413)
            self.assertEqual(response.json()["code"], "RESOURCE_EXCEEDED")

    def test_chunked_body_limit(self):
        head = b'--demo\r\nContent-Disposition: form-data; name="file"; filename="a.csv"\r\n\r\n'
        with patch("datatalk.app.MAX_REQUEST_BYTES", 2 * 1024 * 1024):
            response = self.client.post("/api/files", content=iter([head] + [b"x" * 1048576] * 3),
                                        headers={"content-type": "multipart/form-data; boundary=demo"})
        self.assertEqual(response.status_code, 413)

    def test_incomplete_multipart_does_not_replace_data(self):
        first = self.upload().json()["file_id"]
        head = b'--demo\r\nContent-Disposition: form-data; name="file"; filename="a.csv"\r\n\r\n'
        response = self.client.post("/api/files", content=head + SAMPLE + b"\r\n--demo\r\n",
                                    headers={"content-type": "multipart/form-data; boundary=demo"})
        self.assert_invalid(response)
        self.assertEqual(get_schema(first), SAMPLE_SALES_SCHEMA)
