"""Deterministic clarification of common ambiguities in the sales sample."""

import re
from typing import Mapping

from .sql_generator import GenerationError, TableSchema, generate_sql
from .errors import DataError
from .validation import check_confirmed_sql
from .question_screen import screen_question


QUESTIONS = {
    "metric": {
        "question": "这里的“销量”是指销售数量还是销售金额？",
        "options": {"quantity": "销售数量", "amount": "销售金额"},
    },
    "order_status": {
        "question": "统计时应包含哪些订单？",
        "options": {"completed": "仅已完成订单", "all": "全部订单（包括已取消订单）"},
    },
}


def _status_is_explicit(question: str) -> bool:
    # Explicit status filters (including exclusions) remain part of the question.
    if re.search(r"(?:已完成|已取消)(?:的)?订单", question):
        return True
    return bool(re.search(r"(?:全部订单|所有订单|订单状态不限|不限订单状态|包括已取消订单)", question))


def next_clarification(question: str, schema: TableSchema,
                       answers: Mapping[str, str] | None = None) -> dict | None:
    """Return the next required question, or None when covered rules are satisfied.

    The caller must keep the original question, schema and answers together and
    use the same values for every step. This is not a general ambiguity detector.
    """
    if not question or not question.strip():
        raise GenerationError("问题不能为空。")
    screen_question(question, schema)
    answers = {} if answers is None else dict(answers)
    for key, value in answers.items():
        if key not in QUESTIONS or value not in QUESTIONS[key]["options"]:
            raise GenerationError("无效的澄清选项。")
    names = {column.name for column in schema.columns}
    has_sales_metric = bool(re.search(r"销售额|销售金额|销售总额|营业额|营收|订单金额|销量", question))
    ambiguous_metric = "销量" in question and not re.search(r"销售数量|销售金额|销售额|订单金额", question)
    if ambiguous_metric and {"销售数量", "订单金额"}.issubset(names) and "metric" not in answers:
        return {"status": "clarification_required", "id": "metric", **QUESTIONS["metric"]}
    # Quantity-based questions still need a status definition when sales/volume is requested.
    if has_sales_metric and "订单状态" in names and not _status_is_explicit(question) and "order_status" not in answers:
        return {"status": "clarification_required", "id": "order_status", **QUESTIONS["order_status"]}
    return None


def process_question(question: str, schema: TableSchema, *, answers: Mapping[str, str] | None = None,
                     endpoint: str, model: str, api_key: str, timeout: float = 30) -> dict:
    """Return clarification_required or sql_generated; never execute SQL."""
    answers = {} if answers is None else dict(answers)
    pending = next_clarification(question, schema, answers)
    if pending:
        return pending
    confirmed = {key: QUESTIONS[key]["options"][value] for key, value in answers.items()}
    correction = None
    for attempt in (1, 2):
        kwargs = {"endpoint": endpoint, "model": model, "api_key": api_key,
                  "timeout": timeout, "clarifications": confirmed}
        if correction:
            kwargs["correction"] = correction
        result = generate_sql(question, schema, **kwargs)
        try:
            check_confirmed_sql(result["sql"], answers)
        except DataError as exc:
            if exc.code != "NOT_ANALYZABLE" or attempt == 2:
                raise
            correction = ("上次生成的查询未通过已确认口径检查。请严格按 clarifications 中"
                          "选择的指标字段及订单范围重新生成 SQL。")
            continue
        return {"status": "sql_generated", **result, "clarifications": confirmed,
                "generation_attempts": attempt}
