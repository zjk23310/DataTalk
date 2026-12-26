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
        self.assertIsNone(next_clarification("各商品类别的销售额分别是多少（仅已完成）？", SAMPLE_SALES_SCHEMA))
        self.assertIsNone(next_clarification("单笔订单金额大于 200 的订单有几笔（含取消）？", SAMPLE_SALES_SCHEMA))
        self.assertIsNone(next_clarification("2026 年 3 月销售额比 2 月少了多少钱（仅已完成）？", SAMPLE_SALES_SCHEMA))

    def test_new_semantic_ambiguities_before_model(self):
        cases = [
            ("卖得最好的商品是哪个？", "ranking_metric"),
            ("排名前三的是什么？", "ranking_granularity"),
            ("客单价是多少？", "average_order_value"),
            ("哪个品类贡献最大？", "contribution_metric"),
        ]
        for question, expected in cases:
            with self.subTest(question=question):
                self.assertEqual(next_clarification(question, SAMPLE_SALES_SCHEMA)["id"], expected)

    def test_ranking_and_contribution_follow_up_clarifications(self):
        following = [
            ("卖得最好的商品是哪个？", {"ranking_metric": "amount"}, "order_status"),
            ("排名前三的是什么？", {"ranking_granularity": "product"}, "ranking_metric"),
            ("客单价是多少？", {"average_order_value": "order_count"}, "order_status"),
            ("哪个品类贡献最大？", {"contribution_metric": "amount_share"}, "order_status"),
        ]
        for question, answers, expected in following:
            with self.subTest(question=question):
                self.assertEqual(
                    next_clarification(question, SAMPLE_SALES_SCHEMA, answers=answers)["id"],
                    expected,
                )

    def test_invalid_answer_does_not_call_model(self):
        with patch("datatalk.clarification.generate_sql") as generate:
            with self.assertRaises(GenerationError):
                process_question("销量多少？", SAMPLE_SALES_SCHEMA, answers={"metric": "other"},
                                 endpoint="", model="", api_key="")
            generate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
