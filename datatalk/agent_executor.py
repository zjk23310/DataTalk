"""Execute a bounded filter/aggregate/sort/limit plan on the current CSV.

The plan is re-validated against the current file before SQL is built. Only
validated field names and safely quoted literals enter the generated SQL, which
is then executed through the existing read-only DuckDB safety path. SQL text
from the model is never accepted.
"""

import math

from .agent_planner import validate_plan
from .data_service import execute_query, get_schema
from .errors import DataError
from .sql_generator import GenerationError

_OPERATORS = {"eq": "=", "ne": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}


def _identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _literal(value) -> str:
    if isinstance(value, str):
        if "\x00" in value:
            raise DataError("INVALID_ARGUMENT", "筛选值无效。")
        return "'" + value.replace("'", "''") + "'"
    if type(value) is int:
        return str(value)
    if isinstance(value, float) and math.isfinite(value):
        return repr(value)
    raise DataError("INVALID_ARGUMENT", "筛选值无效。")


def _build_sql(plan: dict) -> str:
    filters, aggregate, sort, limit = [], None, None, None
    for step in plan["steps"]:
        tool, args = step["tool"], step["arguments"]
        if tool == "filter":
            filters.append(args)
        elif tool == "aggregate":
            aggregate = args
        elif tool == "sort":
            sort = args
        elif tool == "limit":
            limit = args
        else:
            raise DataError("NOT_SUPPORTED", "当前执行器仅支持 filter、aggregate、sort、limit 工具组合。")
    clauses = [
        f'{_identifier(a["field"])} {_OPERATORS[a["operator"]]} {_literal(a["value"])}'
        for a in filters
    ]
    groups = aggregate["group_by"]
    selected = [_identifier(name) for name in groups]
    selected.append(
        f'{aggregate["operation"].upper()}({_identifier(aggregate["measure"])}) AS "value"'
    )
    sql = "SELECT " + ", ".join(selected) + ' FROM "sales"'
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    if groups:
        sql += " GROUP BY " + ", ".join(_identifier(name) for name in groups)
    if sort:
        sql += f' ORDER BY {_identifier(sort["field"])} {sort["direction"].upper()}'
    if limit:
        sql += f' LIMIT {limit["count"]}'
    return sql


def execute_plan(file_id: str, plan: dict) -> dict:
    """Re-validate and execute a plan; raise DataError with a readable message.

    Accepts a ready plan from ``agent_planner`` (an optional ``confirmed`` key
    is ignored here). Only plans made of filter, aggregate, sort and limit are
    supported; plans using calculate_duration are rejected.
    """
    schema = get_schema(file_id)
    candidate = plan
    if isinstance(plan, dict) and "confirmed" in plan:
        if not isinstance(plan["confirmed"], dict):
            raise DataError("INVALID_ARGUMENT", "计划格式不符合要求。")
        candidate = {key: value for key, value in plan.items() if key != "confirmed"}
    try:
        checked = validate_plan(candidate, schema)
    except GenerationError as exc:
        raise DataError("INVALID_ARGUMENT", str(exc)) from None
    return execute_query(file_id, _build_sql(checked))
