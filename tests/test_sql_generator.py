import csv
import json
from pathlib import Path
import sqlite3
import threading
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError

from datatalk.sql_generator import GenerationError, ModelRefusal, ModelTimeout, SAMPLE_SALES_SCHEMA, generate_sql


class ModelHandler(BaseHTTPRequestHandler):
    response = {}
    received = None
    status = 200

    def do_POST(self):
        self.__class__.received = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        data = json.dumps(self.__class__.response, ensure_ascii=False).encode("utf-8")
        self.send_response(self.__class__.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class GeneratorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), ModelHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.endpoint = f"http://127.0.0.1:{cls.server.server_port}/v1/chat/completions"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def setUp(self):
        ModelHandler.status = 200
        ModelHandler.received = None

    def generate(self, question="各商品类别的销售总额是多少？"):
        return generate_sql(question, SAMPLE_SALES_SCHEMA, endpoint=self.endpoint,
                            model="test-model", api_key="test-key")

    def test_request_and_sample_sql_result(self):
        sql = 'SELECT "商品类别", SUM("订单金额") FROM "sales" GROUP BY "商品类别"'
        ModelHandler.response = {"choices": [{"message": {"content": json.dumps({"sql": sql, "message": ""})}}]}
        result = self.generate()
        request = ModelHandler.received
        data = json.loads(request["messages"][1]["content"])
        self.assertEqual(data["question"], "各商品类别的销售总额是多少？")
        self.assertEqual(data["table"], "sales")
        self.assertEqual({column["name"] for column in data["columns"]},
                         {column.name for column in SAMPLE_SALES_SCHEMA.columns})
        self.assertNotIn("O001", json.dumps(request, ensure_ascii=False))
        # Execute only the known, fixed mock SQL against the synthetic data.
        with sqlite3.connect(":memory:") as db:
            db.execute('CREATE TABLE sales ("商品类别" TEXT, "订单金额" REAL)')
            path = Path(__file__).resolve().parents[1] / "data" / "sample_sales.csv"
            with path.open(encoding="utf-8", newline="") as f:
                db.executemany('INSERT INTO sales VALUES (?, ?)',
                               [(row["商品类别"], float(row["订单金额"])) for row in csv.DictReader(f)])
            self.assertEqual(dict(db.execute(result["sql"]).fetchall()),
                             {"食品": 785.0, "家居": 532.0, "文具": 330.0})

    def test_invalid_model_response(self):
        ModelHandler.response = {"choices": [{"message": {"content": "not JSON"}}]}
        with self.assertRaisesRegex(GenerationError, "格式"):
            self.generate()

    def test_confirmed_metric_rewrites_only_resolved_question(self):
        ModelHandler.response = {"choices": [{"message": {"content": '{"sql":"SELECT 1", "message":""}'}}]}
        generate_sql("各商品的销量是多少？", SAMPLE_SALES_SCHEMA, endpoint=self.endpoint,
                     model="test-model", api_key="test-key", clarifications={"metric": "销售金额"})
        payload = json.loads(ModelHandler.received["messages"][1]["content"])
        self.assertEqual(payload["question"], "各商品的销量是多少？")
        self.assertEqual(payload["resolved_question"], "各商品的销售金额是多少？")

    def test_model_cannot_answer(self):
        ModelHandler.response = {"choices": [{"message": {"content": '{"sql":"", "message":"缺少字段"}'}}]}
        with self.assertRaisesRegex(ModelRefusal, "缺少字段") as result:
            self.generate()
        self.assertEqual(result.exception.code, "NOT_ANALYZABLE")

    def test_structured_refusal_code_and_unknown_fallback(self):
        for code, expected in [("NO_SUCH_FIELD", "NO_SUCH_FIELD"), ("UNTRUSTED_CODE", "NOT_ANALYZABLE")]:
            ModelHandler.response = {"choices": [{"message": {"content": json.dumps(
                {"sql": "", "code": code, "message": "缺少字段"}, ensure_ascii=False)}}]}
            with self.assertRaises(ModelRefusal) as result:
                self.generate()
            self.assertEqual(result.exception.code, expected)

    def test_timeout_distinct_from_connection_failure(self):
        with patch("datatalk.sql_generator.urlopen", side_effect=URLError(TimeoutError("timeout"))):
            with self.assertRaises(ModelTimeout):
                self.generate()
        with patch("datatalk.sql_generator.urlopen", side_effect=URLError("offline")):
            with self.assertRaises(GenerationError) as result:
                self.generate()
            self.assertNotIsInstance(result.exception, ModelTimeout)
        for status in (408, 504):
            err = HTTPError(self.endpoint, status, "timeout", {}, None)
            with patch("datatalk.sql_generator.urlopen", side_effect=err):
                with self.assertRaises(ModelTimeout):
                    self.generate()
        err = HTTPError(self.endpoint, 429, "rate limit", {}, None)
        with patch("datatalk.sql_generator.urlopen", side_effect=err):
            with self.assertRaises(GenerationError) as result:
                self.generate()
            self.assertNotIsInstance(result.exception, ModelTimeout)

    def test_conflicting_sql_and_refusal_code_is_rejected(self):
        ModelHandler.response = {"choices": [{"message": {"content": json.dumps(
            {"sql": "SELECT 1", "code": "POLICY_DENIED", "message": "拒绝"})}}]}
        with self.assertRaises(GenerationError):
            self.generate()

    def test_http_error_and_empty_question(self):
        ModelHandler.status = 401
        ModelHandler.response = {"error": "secret details"}
        with self.assertRaisesRegex(GenerationError, "HTTP 401"):
            self.generate()
        with self.assertRaisesRegex(GenerationError, "问题不能为空"):
            self.generate(" ")


if __name__ == "__main__":
    unittest.main()
