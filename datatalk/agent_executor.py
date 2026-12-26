"""Execute a bounded analysis plan on the current CSV.

Plans are re-validated against the current file before SQL is built. Only
validated field names and safely quoted literals enter the generated SQL, which
is executed through the existing read-only DuckDB safety path. SQL text from
the model is never accepted. Length calculations use the user-confirmed
timezone, cross-day, overlap and output-unit settings.
"""

import math
import re

from .agent_planner import ARITHMETIC, SUMMARY_TOOLS, summary_labels, validate_plan
from .data_service import execute_query, get_schema
from .errors import DataError
from .sql_generator import GenerationError

_OPERATORS = {"eq": "=", "ne": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
_DURATION_CONFIRMATIONS = {
    "timezone": {"UTC", "Asia/Shanghai"},
    "cross_day": {"split", "start_day"},
    "overlap": {"separate", "union"},
    "unit": {"seconds", "minutes", "hours"},
}
_CONFIRMATION_LABELS = {
    "timezone": "时区",
    "cross_day": "跨天规则",
    "overlap": "重叠规则",
    "unit": "输出单位",
}
_UNIT_DIVISOR = {"seconds": 1.0, "minutes": 60.0, "hours": 3600.0}
_EXISTING_UNIT_SECONDS = {"seconds": 1, "minutes": 60, "hours": 3600}
# Only accept zone-free ISO-style text. DuckDB may otherwise accept timezone
# suffixes while silently discarding them when casting to TIMESTAMP.
_LOCAL_TIME_PATTERN = (
    r"^\s*[0-9]{4}-[0-9]{2}-[0-9]{2}"
    r"(?:[Tt ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?)?\s*$"
)
# Used for diagnostics only; the local-format allowlist remains authoritative.
_OFFSET_PATTERN = (
    r"^\s*[0-9]{4}[-/][0-9]{1,2}[-/][0-9]{1,2}"
    r"(?:[Tt ][0-9]{1,2}:[0-9]{1,2}(?::[0-9]{1,2}(?:\.[0-9]+)?)?)?"
    r"\s*(?:[Zz]|[+-][0-9]{2}(?::?[0-9]{2}){0,2}|[A-Za-z_]+(?:/[A-Za-z0-9_+.-]+)*)\s*$"
)
_INTERNAL_KEYS = (
    "start_ts", "end_ts", "start_abs", "end_abs", "offset", "i", "day_start",
    "next_day", "seg_start", "seg_end", "seg_start_abs", "seg_end_abs",
    "prev_end", "new_island", "island",
)
_TOP_N_DAYS_QUESTION = re.compile(
    r"(?:最高|最低|最大|最小|最热|最冷|最多|最少)[^，。？?]{0,20}?"
    r"(?:\d+|[一二两三四五六七八九十百千万]+)\s*(?:个)?\s*(?:天|日|日期)",
    re.IGNORECASE,
)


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


def _filter_clauses(filters) -> list[str]:
    return [
        f'{_identifier(a["field"])} {_OPERATORS[a["operator"]]} {_literal(a["value"])}'
        for a in filters
    ]


def _where_sql(clauses: list[str]) -> str:
    return " WHERE " + " AND ".join(clauses) if clauses else ""


def _display_fields(fields: list[str], limit: int = 3) -> str:
    shown = "、".join(fields[:limit])
    if len(fields) > limit:
        return f"{shown} 等 {len(fields)} 个字段"
    return shown


def _order_sql(sort, tie_fields: list[str], *, default_order: bool = False) -> str:
    """Stable ordering: requested field, then remaining fields; nulls always last."""
    if sort:
        terms = [f'{_identifier(sort["field"])} {sort["direction"].upper()} NULLS LAST']
        terms.extend(
            f'{_identifier(name)} ASC NULLS LAST'
            for name in tie_fields if name != sort["field"]
        )
    elif default_order and tie_fields:
        terms = [f'{_identifier(name)} ASC NULLS LAST' for name in tie_fields]
    else:
        return ""
    return " ORDER BY " + ", ".join(terms)


def _limit_note(sort, tie_fields: list[str], limit) -> str:
    if not limit:
        return ""
    count = limit["count"]
    if sort:
        tie = [name for name in tie_fields if name != sort["field"]]
        if tie:
            return f"空值排在最后；并列时按 {_display_fields(tie)} 升序，仅返回前 {count} 行。"
        return f"空值排在最后；仅返回前 {count} 行。"
    if tie_fields:
        return f"未指定排序，按 {_display_fields(tie_fields)} 升序（空值置后），仅返回前 {count} 行。"
    return f"仅返回前 {count} 行。"


def _append_note(message: str, note: str) -> str:
    return f"{message} {note}".strip() if message else note


def _detail_grain_note(file_id, question, schema, filters, fields) -> str | None:
    """Prevent record counts from being silently presented as distinct days."""
    if not question or not _TOP_N_DAYS_QUESTION.search(question):
        return None
    types = {column.name: column.type.upper() for column in schema.columns}
    date_fields = [name for name in fields if types.get(name) in ("DATE", "TIMESTAMP")]
    if len(date_fields) != 1:
        raise DataError(
            "NOT_ANALYZABLE",
            "问题按“天/日期”询问前 N 项，但计划没有选择唯一的日期字段；"
            "无法判断记录数与天数是否一致。请按日期分组取最高/最低值，或明确要求前 N 条记录。",
        )
    date_field = date_fields[0]
    date_col = _identifier(date_field)
    check_sql = (
        'SELECT COUNT(*) AS "total", '
        f'COUNT({date_col}) AS "non_null", '
        f'COUNT(DISTINCT {date_col}) AS "distinct_dates" '
        'FROM "sales"' + _where_sql(_filter_clauses(filters))
    )
    checked = execute_query(file_id, check_sql)
    total, non_null, distinct_dates = checked["rows"][0] if checked["rows"] else (0, 0, 0)
    if total and (non_null != total or distinct_dates != total):
        raise DataError(
            "NOT_ANALYZABLE",
            f"日期字段「{date_field}」存在空值或同一天多条记录，"
            "无法把前 N 条记录当作前 N 天；请按日期分组取最高/最低值，"
            "或明确要求前 N 条记录。",
        )
    if total:
        return f"已核对：日期字段「{date_field}」每个日期仅一行，按记录返回前 N 条即按天前 N 项。"
    return None


def _split_steps(plan: dict):
    filters, duration, select_fields, aggregate, sort, limit = [], None, None, None, None, None
    derived = None
    for step in plan["steps"]:
        tool, args = step["tool"], step["arguments"]
        if tool == "filter":
            filters.append(args)
        elif tool == "calculate_duration":
            duration = args
        elif tool == "derive":
            derived = args
        elif tool == "select":
            select_fields = args["fields"]
        elif tool == "aggregate":
            aggregate = args
        elif tool == "sort":
            sort = args
        elif tool == "limit":
            limit = args
        else:
            raise DataError(
                "NOT_SUPPORTED",
                "当前执行器仅支持 filter、calculate_duration、select、aggregate、sort、limit 工具组合。",
            )
    return filters, duration, derived, select_fields, aggregate, sort, limit


def _detail_sql(filters, fields, sort, limit, source='"sales"') -> str:
    sql = (
        "SELECT " + ", ".join(_identifier(name) for name in fields) + " FROM " + source
        + _where_sql(_filter_clauses(filters))
    )
    sql += _order_sql(sort, fields, default_order=bool(limit))
    if limit:
        sql += f' LIMIT {limit["count"]}'
    return sql


def _metric_sql(aggregate) -> str:
    measure = _identifier(aggregate["measure"])
    operation = aggregate["operation"]
    if operation == "distinct_count":
        return f"COUNT(DISTINCT {measure})"
    return f"{operation.upper()}({measure})"


def _arithmetic_sql(args, schema):
    left, right = _identifier(args["left"]), _identifier(args["right"])
    types = {c.name: c.type.upper() for c in schema.columns}
    if types[args["left"]] == types[args["right"]] == "INTEGER":
        left = f"CAST({left} AS BIGINT)"
    if args["operator"] == "divide":
        right = f"NULLIF({right}, 0)"
    return f'{left} {ARITHMETIC[args["operator"]]} {right}'


def _date_sql(op, timestamp):
    if op == "month":
        return f"STRFTIME({timestamp}, '%Y-%m')"
    if op == "weekday_type":
        return f"CASE WHEN EXTRACT(ISODOW FROM {timestamp}) <= 5 THEN '周一至周五' ELSE '周末' END"
    part = {"year": "YEAR", "weekday": "ISODOW", "hour": "HOUR"}[op]
    return f"EXTRACT({part} FROM {timestamp})"


def _derived_source(file_id, args, schema, filters):
    where = _where_sql(_filter_clauses(filters))
    if "field" in args:
        field = args["field"]
        dtype = next(c.type.upper() for c in schema.columns if c.name == field)
        ts = _local_timestamp(field, dtype in ("VARCHAR", "STRING"))
        invalid = f"({ts}) IS NULL"
        if args["operator"] == "hour" and dtype != "TIMESTAMP":
            invalid += f" OR NOT REGEXP_MATCHES({_identifier(field)}, '[Tt ][0-9]{{2}}:')"
        check = f'SELECT COUNT(*) FILTER (WHERE {invalid}) FROM "sales"{where}'
        count = execute_query(file_id, check)["rows"][0][0]
        if count:
            raise DataError("NOT_ANALYZABLE", f"有 {count} 条日期为空、格式无效或缺少必要时间。请使用不含时区的本地日期时间。")
        expression = _date_sql(args["operator"], ts)
    else:
        expression = _arithmetic_sql(args, schema)
    return f'(SELECT *, {expression} AS {_identifier(args["name"])} FROM "sales"{where}) AS derived'


def _execute_summary(file_id, checked, confirmed, schema):
    step = checked["steps"][-1]
    tool, args = step["tool"], step["arguments"]
    if confirmed != {tool: "confirm"}:
        raise DataError("INVALID_ARGUMENT", "请先确认汇总字段和统计范围。")
    filters = [s["arguments"] for s in checked["steps"][:-1]]
    groups = [_identifier(name) for name in args.get("group_by", [])]
    labels = summary_labels(step)
    if tool == "sum_product":
        product = _arithmetic_sql({**args, "operator": "multiply"}, schema)
        expressions = [f"SUM({product})"]
        note = "逐行相乘后求和，跳过任一字段为空的行，零和负数照计。"
    else:
        expressions = [_metric_sql(metric) for metric in args["metrics"]]
        note = "各指标按原始单位独立统计，分别忽略本列空值。"
    selected = groups + [f"{expr} AS {_identifier(label)}" for expr, label in zip(expressions, labels)]
    sql = "SELECT " + ", ".join(selected) + ' FROM "sales"' + _where_sql(_filter_clauses(filters))
    if groups:
        sql += " GROUP BY " + ", ".join(groups)
    result = execute_query(file_id, sql)
    result["message"] = _append_note(result["message"], note)
    return result


def _aggregate_sql(filters, aggregate, sort, limit, units=None, source='"sales"') -> str:
    clauses = _filter_clauses(filters)
    groups = aggregate["group_by"]
    selected = [_identifier(name) for name in groups]
    expression = _metric_sql(aggregate)
    if units:
        factor_in = _EXISTING_UNIT_SECONDS[units["input_unit"]]
        factor_out = _EXISTING_UNIT_SECONDS[units["output_unit"]]
        expression = f"({expression} * {factor_in}.0 / {factor_out}.0)"
    selected.append(f'{expression} AS "value"')
    sql = "SELECT " + ", ".join(selected) + " FROM " + source
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    if groups:
        sql += " GROUP BY " + ", ".join(_identifier(name) for name in groups)
    sql += _order_sql(sort, groups, default_order=bool(limit))
    if limit:
        sql += f' LIMIT {limit["count"]}'
    return sql


def _internal_names(schema) -> dict[str, str]:
    used = {column.name.casefold() for column in schema.columns} | {
        "duration_seconds", "duration_date", "value",
    }
    names = {}
    for key in _INTERNAL_KEYS:
        name = f"__dt_{key}"
        while name.casefold() in used:
            name += "_"
        used.add(name.casefold())
        names[key] = name
    return names


def _offset_flag(column: str, is_text: bool) -> str:
    if not is_text:
        return "FALSE"
    return (
        f"COALESCE(REGEXP_MATCHES(CAST({_identifier(column)} AS VARCHAR), "
        f"{_literal(_OFFSET_PATTERN)}), FALSE)"
    )


def _local_timestamp(column: str, is_text: bool) -> str:
    value = _identifier(column)
    if not is_text:
        return f"TRY_CAST({value} AS TIMESTAMP)"
    return (f"CASE WHEN REGEXP_MATCHES(CAST({value} AS VARCHAR), {_literal(_LOCAL_TIME_PATTERN)}) "
            f"THEN TRY_CAST({value} AS TIMESTAMP) ELSE NULL END")


def _filtered_cte(filters, start_col, end_col, names, extra_columns, start_is_text, end_is_text) -> str:
    selected = [_identifier(name) for name in extra_columns]
    selected.append(
        f'{_local_timestamp(start_col, start_is_text)} AS {_identifier(names["start_ts"])}'
    )
    selected.append(
        f'{_local_timestamp(end_col, end_is_text)} AS {_identifier(names["end_ts"])}'
    )
    selected.append(
        f"({_offset_flag(start_col, start_is_text)} OR "
        f"{_offset_flag(end_col, end_is_text)}) AS {_identifier(names['offset'])}"
    )
    where = _where_sql(_filter_clauses(filters))
    return "filtered AS (SELECT " + ", ".join(selected) + ' FROM "sales"' + where + ")"


def _require_duration_confirmations(confirmed):
    if not isinstance(confirmed, dict):
        raise DataError("INVALID_ARGUMENT", "计算时长需要确认时区、跨天、重叠和输出单位。")
    missing = [key for key in _DURATION_CONFIRMATIONS if key not in confirmed]
    if missing:
        labels = "、".join(_CONFIRMATION_LABELS[key] for key in missing)
        raise DataError("INVALID_ARGUMENT", f"计算时长缺少必要确认：{labels}。")
    if any(key not in _DURATION_CONFIRMATIONS for key in confirmed):
        raise DataError("INVALID_ARGUMENT", "计算时长的确认项无效。")
    for key, options in _DURATION_CONFIRMATIONS.items():
        if not isinstance(confirmed[key], str) or confirmed[key] not in options:
            raise DataError("INVALID_ARGUMENT", f"无效的{_CONFIRMATION_LABELS[key]}确认值。")
    return confirmed


def _skipped_message(offset: int, invalid: int, negative: int) -> str:
    parts = []
    if offset:
        parts.append(f"{offset} 条带时区信息的时间记录")
    if invalid:
        parts.append(f"{invalid} 条空值或无法解析的时间记录")
    if negative:
        parts.append(f"{negative} 条结束早于开始的记录")
    if not parts:
        return ""
    return "已跳过 " + "、".join(parts) + "。"


def _build_duration_sql(filters, duration, aggregate, sort, limit, schema, confirmed, derived=None):
    names = _internal_names(schema)
    q = _identifier
    start_col, end_col = duration["start"], duration["end"]
    zone = _literal(confirmed["timezone"])
    start_ts = q(names["start_ts"])
    end_ts = q(names["end_ts"])
    start_abs = q(names["start_abs"])
    end_abs = q(names["end_abs"])
    group_cols = aggregate["group_by"]
    schema_columns = {column.name for column in schema.columns}
    schema_types = {column.name: column.type.upper() for column in schema.columns}
    start_is_text = schema_types.get(start_col, "").upper() in {"VARCHAR", "STRING", "TEXT"}
    end_is_text = schema_types.get(end_col, "").upper() in {"VARCHAR", "STRING", "TEXT"}
    extra_columns = [name for name in group_cols if name in schema_columns]
    ctes = [_filtered_cte(
        filters, start_col, end_col, names, extra_columns, start_is_text, end_is_text,
    )]
    offset = q(names["offset"])

    ctes.append(
        "valid AS (SELECT *, "
        f"({start_ts} AT TIME ZONE {zone}) AS {start_abs}, "
        f"({end_ts} AT TIME ZONE {zone}) AS {end_abs} "
        "FROM filtered "
        f"WHERE NOT {offset} AND {start_ts} IS NOT NULL AND {end_ts} IS NOT NULL "
        f"AND {end_ts} >= {start_ts})"
    )

    seg_start_abs = q(names["seg_start_abs"])
    seg_end_abs = q(names["seg_end_abs"])
    if confirmed["cross_day"] == "split":
        i = q(names["i"])
        day_start = q(names["day_start"])
        next_day = q(names["next_day"])
        seg_start = q(names["seg_start"])
        seg_end = q(names["seg_end"])
        ctes.append(
            "expanded AS (SELECT *, "
            "UNNEST(RANGE(0, DATE_DIFF('day', CAST("
            f"{start_ts} AS DATE), CAST({end_ts} AS DATE)) + 1)) AS {i} "
            "FROM valid)"
        )
        ctes.append(
            "day_bounds AS (SELECT *, "
            f"CAST(CAST({start_ts} AS DATE) + CAST({i} AS INTEGER) AS TIMESTAMP) AS {day_start}, "
            f"CAST(CAST({start_ts} AS DATE) + CAST({i} AS INTEGER) + 1 AS TIMESTAMP) AS {next_day} "
            "FROM expanded)"
        )
        ctes.append(
            "segments AS (SELECT *, "
            f"GREATEST({start_ts}, {day_start}) AS {seg_start}, "
            f"LEAST({end_ts}, {next_day}) AS {seg_end} "
            "FROM day_bounds)"
        )
        ctes.append(
            "intervals AS (SELECT *, "
            f'CAST({seg_start} AS DATE) AS "duration_date", '
            f"({seg_start} AT TIME ZONE {zone}) AS {seg_start_abs}, "
            f"({seg_end} AT TIME ZONE {zone}) AS {seg_end_abs}, "
            f'EPOCH({seg_end} AT TIME ZONE {zone}) - EPOCH({seg_start} AT TIME ZONE {zone}) AS "duration_seconds" '
            "FROM segments "
            f"WHERE {seg_end} > {seg_start} OR {start_ts} = {end_ts})"
        )
    else:
        ctes.append(
            "intervals AS (SELECT *, "
            f'CAST({start_ts} AS DATE) AS "duration_date", '
            f"{start_abs} AS {seg_start_abs}, "
            f"{end_abs} AS {seg_end_abs}, "
            f'EPOCH({end_abs}) - EPOCH({start_abs}) AS "duration_seconds" '
            "FROM valid)"
        )

    base_cte = "intervals"
    if derived:
        expression = _date_sql(derived["operator"], q("duration_date"))
        ctes.append(f'calendar AS (SELECT *, {expression} AS {q(derived["name"])} FROM intervals)')
        base_cte = "calendar"
    if confirmed["overlap"] == "union":
        group_sql = ", ".join(q(name) for name in group_cols)
        partition = f"PARTITION BY {group_sql} " if group_sql else ""
        ctes.append(
            "ordered AS (SELECT *, "
            f"MAX({seg_end_abs}) OVER ({partition}ORDER BY {seg_start_abs}, {seg_end_abs} "
            f"ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS {q(names['prev_end'])} "
            f"FROM {base_cte})"
        )
        ctes.append(
            "marked AS (SELECT *, "
            f"CASE WHEN {q(names['prev_end'])} IS NULL OR {seg_start_abs} >= {q(names['prev_end'])} "
            f"THEN 1 ELSE 0 END AS {q(names['new_island'])} "
            "FROM ordered)"
        )
        ctes.append(
            "islands AS (SELECT *, "
            f"SUM({q(names['new_island'])}) OVER ({partition}ORDER BY {seg_start_abs}, {seg_end_abs} "
            f"ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS {q(names['island'])} "
            "FROM marked)"
        )
        merged_select = [q(name) for name in group_cols]
        merged_select.extend([
            f"MIN({seg_start_abs}) AS {seg_start_abs}",
            f"MAX({seg_end_abs}) AS {seg_end_abs}",
            f'EPOCH(MAX({seg_end_abs})) - EPOCH(MIN({seg_start_abs})) AS "duration_seconds"',
        ])
        merged_group = ", ".join([q(name) for name in group_cols] + [q(names["island"])])
        ctes.append(
            "merged AS (SELECT " + ", ".join(merged_select)
            + " FROM islands GROUP BY " + merged_group + ")"
        )
        base_cte = "merged"

    measure = q(aggregate["measure"])
    operation = aggregate["operation"]
    if operation == "distinct_count":
        value_expr = f"COUNT(DISTINCT {measure})"
    elif operation in ("max", "min"):
        value_expr = f"{operation.upper()}({measure})"
    elif operation == "count":
        value_expr = f"COUNT({measure})"
    else:
        value_expr = f'{"SUM" if operation == "sum" else "AVG"}({measure})'
    if operation in ("sum", "avg", "max", "min"):
        divisor = _UNIT_DIVISOR[confirmed["unit"]]
        if divisor != 1:
            value_expr = f"({value_expr} / {divisor})"
    selected = [q(name) for name in group_cols] + [f'{value_expr} AS "value"']
    final = "SELECT " + ", ".join(selected) + f" FROM {base_cte}"
    if group_cols:
        final += " GROUP BY " + ", ".join(q(name) for name in group_cols)
    final += _order_sql(sort, group_cols, default_order=bool(limit))
    if limit:
        final += f' LIMIT {limit["count"]}'
    sql = "WITH " + ",\n".join(ctes) + "\n" + final

    diagnostics = _filtered_cte(
        filters, start_col, end_col, names, [], start_is_text, end_is_text,
    )
    diagnostics_sql = (
        "WITH " + diagnostics + " "
        'SELECT COUNT(*) AS "total", '
        f'COUNT(*) FILTER (WHERE {offset}) AS "offset", '
        f'COUNT(*) FILTER (WHERE NOT {offset} AND ({start_ts} IS NULL OR {end_ts} IS NULL)) AS "invalid", '
        f'COUNT(*) FILTER (WHERE NOT {offset} AND {start_ts} IS NOT NULL AND {end_ts} IS NOT NULL '
        f'AND {end_ts} < {start_ts}) AS "negative", '
        f'COUNT(*) FILTER (WHERE NOT {offset} AND {start_ts} IS NOT NULL AND {end_ts} IS NOT NULL '
        f'AND {end_ts} >= {start_ts}) AS "valid" '
        "FROM filtered"
    )
    return sql, diagnostics_sql


def execute_plan(file_id: str, plan: dict, *, question: str | None = None) -> dict:
    """Re-validate and execute a plan; raise DataError with a readable message.

    Accepts a ready plan from ``agent_planner``. Detail plans use ``select``;
    aggregate plans use ``aggregate``. A plan containing ``calculate_duration``
    must carry confirmed timezone, cross_day, overlap and unit choices; missing
    or invalid choices are rejected before any query runs.
    """
    schema = get_schema(file_id)
    candidate = plan
    confirmed = None
    if isinstance(plan, dict) and "confirmed" in plan:
        if not isinstance(plan["confirmed"], dict):
            raise DataError("INVALID_ARGUMENT", "计划格式不符合要求。")
        confirmed = plan["confirmed"]
        candidate = {key: value for key, value in plan.items() if key != "confirmed"}
    try:
        checked = validate_plan(candidate, schema)
    except GenerationError as exc:
        raise DataError("INVALID_ARGUMENT", str(exc)) from None

    if checked["steps"][-1]["tool"] in SUMMARY_TOOLS:
        return _execute_summary(file_id, checked, confirmed, schema)
    filters, duration, derived, select_fields, aggregate, sort, limit = _split_steps(checked)
    source = '"sales"'
    if derived:
        confirmed = dict(confirmed or {})
        if confirmed.pop("derive", None) != "confirm":
            raise DataError("INVALID_ARGUMENT", "请先确认临时字段的计算口径。")
        if duration is None:
            source = _derived_source(file_id, derived, schema, filters)
    if select_fields is not None:
        if duration is not None or aggregate is not None:
            raise DataError("INVALID_ARGUMENT", "明细查询不能与聚合或计算时长步骤组合。")
        grain_note = _detail_grain_note(file_id, question, schema, filters, select_fields)
        result = execute_query(file_id, _detail_sql([] if derived else filters, select_fields, sort, limit, source))
        note = _limit_note(sort, select_fields, limit)
        notes = " ".join(item for item in (grain_note, note) if item)
        if notes:
            result["message"] = _append_note(result["message"], notes)
        return result

    if aggregate is None:
        raise DataError("INVALID_ARGUMENT", "计划必须包含明细选择或聚合步骤。")
    if duration is None:
        units = None
        if aggregate["measure_kind"] == "duration" and aggregate["operation"] not in (
            "count", "distinct_count",
        ):
            allowed = set(_EXISTING_UNIT_SECONDS)
            if not isinstance(confirmed, dict) or set(confirmed) != {"input_unit", "output_unit"} or any(
                not isinstance(confirmed[key], str) or confirmed[key] not in allowed
                for key in ("input_unit", "output_unit")
            ):
                raise DataError("INVALID_ARGUMENT", "已有时长列需要确认原始单位和输出单位。")
            units = confirmed
        result = execute_query(file_id, _aggregate_sql([] if derived else filters, aggregate, sort, limit, units, source))
        if units:
            result["unit"] = units["output_unit"]
        note = _limit_note(sort, aggregate["group_by"], limit)
        if note:
            result["message"] = _append_note(result["message"], note)
        return result

    confirmed = _require_duration_confirmations(confirmed)
    if aggregate["measure"] != "duration_seconds":
        raise DataError("INVALID_ARGUMENT", "计算时长后的聚合必须使用 duration_seconds。")
    if "duration_seconds" in aggregate["group_by"]:
        raise DataError("NOT_SUPPORTED", "暂不支持按 duration_seconds 分组。")

    sql, diagnostics_sql = _build_duration_sql(
        filters, duration, aggregate, sort, limit, schema, confirmed, derived,
    )
    result = execute_query(file_id, sql)
    diagnostics = execute_query(file_id, diagnostics_sql)
    row = diagnostics["rows"][0] if diagnostics["rows"] else (0, 0, 0, 0, 0)
    _, offset, invalid, negative, _ = row
    warning = _skipped_message(offset, invalid, negative)
    if warning:
        result["message"] = (warning + " " + result["message"]).strip()
    note = _limit_note(sort, aggregate["group_by"], limit)
    if note:
        result["message"] = _append_note(result["message"], note)
    return result
