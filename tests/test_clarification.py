import unittest
from unittest.mock import patch

from datatalk.clarification import next_clarification, process_question
from datatalk.sql_generator import GenerationError, SAMPLE_SALES_SCHEMA


class ClarificationTests(unittest.TestCase):
    def test_both_clarifications_before_model_call(self):
        question = "哪个商品销量最高？"
        config = {"endpoint": "http://127.0.0.1", "model": "test", "api_key": "key"}
        sql = '''SELECT SUM("订单金额") FROM sales WHERE "订单状态" = '已完成' '''
        with patch("datatalk.clarification.generate_sql", return_value={"sql": sql, "message": ""}) as generate:
            first = process_question(question, SAMPLE_SALES_SCHEMA, **config)
            self.assertEqual(first["id"], "metric")
            second = process_question(question, SAMPLE_SALES_SCHEMA, answers={"metric": "amount"}, **config)
            self.assertEqual(second["id"], "order_status")
            generate.assert_not_called()
            result = process_question(question, SAMPLE_SALES_SCHEMA,
                                      answers={"metric": "amount", "order_status": "completed"}, **config)
            self.assertEqual(result["status"], "sql_generated")
            self.assertEqual(generate.call_args.args[0], question)
            self.assertEqual(generate.call_args.kwargs["clarifications"],
                             {"metric": "销售金额", "order_status": "仅已完成订单"})

    def test_metric_mismatch_is_retried_once_with_fixed_feedback(self):
        from datatalk.errors import DataError
        bad = {"sql": 'SELECT SUM("销售数量") FROM sales', "message": ""}
        good = {"sql": 'SELECT SUM("订单金额") FROM sales', "message": ""}
        kwargs = {"answers": {"metric": "amount", "order_status": "all"},
                  "endpoint": "http://127.0.0.1", "model": "test", "api_key": "key"}
        with patch("datatalk.clarification.generate_sql", side_effect=[bad, good]) as generate:
            result = process_question("销量是多少？", SAMPLE_SALES_SCHEMA, **kwargs)
            self.assertEqual(result["sql"], good["sql"])
            self.assertEqual(result["generation_attempts"], 2)
            self.assertIn("correction", generate.call_args.kwargs)
            self.assertNotIn(bad["sql"], generate.call_args.kwargs["correction"])
        with patch("datatalk.clarification.generate_sql", return_value=bad) as generate:
            with self.assertRaises(DataError) as caught:
                process_question("销量是多少？", SAMPLE_SALES_SCHEMA, **kwargs)
            self.assertEqual(caught.exception.code, "NOT_ANALYZABLE")
            self.assertEqual(generate.call_count, 2)

    def test_policy_denial_does_not_trigger_retry(self):
        from datatalk.errors import DataError
        with patch("datatalk.clarification.generate_sql", return_value={"sql": "DROP TABLE sales", "message": ""}) as generate:
            with self.assertRaises(DataError) as caught:
                process_question("销量是多少？", SAMPLE_SALES_SCHEMA,
                                 answers={"metric": "amount", "order_status": "all"},
                                 endpoint="http://127.0.0.1", model="test", api_key="key")
            self.assertEqual(caught.exception.code, "POLICY_DENIED")
            self.assertEqual(generate.call_count, 1)

    def test_explicit_and_ambiguous_status(self):
        self.assertIsNone(next_clarification("已完成订单的销售总额是多少？", SAMPLE_SALES_SCHEMA))
        self.assertIsNone(next_clarification("所有订单的销售额是多少？", SAMPLE_SALES_SCHEMA))
        self.assertEqual(next_clarification("各商品类别的销售额分别是多少？", SAMPLE_SALES_SCHEMA)["id"], "order_status")
        self.assertIsNone(next_clarification("不包括已完成订单的销售额", SAMPLE_SALES_SCHEMA))
        self.assertIsNone(next_clarification("已取消订单的销售额", SAMPLE_SALES_SCHEMA))

    def test_invalid_answer_does_not_call_model(self):
        with patch("datatalk.clarification.generate_sql") as generate:
            with self.assertRaises(GenerationError):
                process_question("销量多少？", SAMPLE_SALES_SCHEMA, answers={"metric": "other"},
                                 endpoint="", model="", api_key="")
            generate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
