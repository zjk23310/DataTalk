"""Structured single-table analysis. Every statement goes through database.query."""

from calendar import monthrange
from datetime import date
from decimal import Decimal, ROUND_CEILING
import re
from time import monotonic
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from . import database
from .errors import DataError
from .ingestion import PUBLIC_TYPES
from .overview import describe

Name = Annotated[str, Field(min_length=1, max_length=128)]
Month = Annotated[str, Field(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]
_OPERATORS = {"eq": "=", "ne": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}


class AnalysisInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    file_id: Name


class Filter(BaseModel):
    model_config = AnalysisInput.model_config
    field: Name
    operator: Literal["eq", "ne", "gt", "gte", "lt", "lte", "is_null", "not_null", "month"]
    value: Annotated[str, Field(max_length=512)] | int | float | None = None


class MetricInput(AnalysisInput):
    operation: Literal["sum", "avg", "min", "max", "count"]
    measure: Name | None = None
    filters: list[Filter] = Field(default_factory=list, max_length=12)


class DrilldownInput(MetricInput):
    group_by: list[Name] = Field(min_length=1, max_length=3)
    month_field: Name | None = None


class ComparisonInput(MetricInput):
    date_field: Name
    month: Month
    comparison: Literal["mom", "yoy"]


class ContributionInput(ComparisonInput):
    operation: Literal["sum", "count"]
    dimension: Name


def _invalid(message):
    raise DataError("INVALID_ARGUMENT", message)


def _identifier(name):
    return '"' + name.replace('"', '""') + '"'


def _month_bounds(month: str, offset: int = 0) -> tuple[str, str]:
    if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", month):
        _invalid("月份应为 YYYY-MM。")
    year, number = map(int, month.split("-"))
    year, index = divmod(year * 12 + number - 1 + offset, 12)
    if not 1 <= year <= 9999:
        _invalid("对比月份超出日期范围。")
    last = monthrange(year, index + 1)[1]
    return date(year, index + 1, 1).isoformat(), date(year, index + 1, last).isoformat()


def _between(column, bounds):
    return f"{column} BETWEEN DATE '{bounds[0]}' AND DATE '{bounds[1]}'"


def _fixed_literal(number: Decimal):
    scale = max(0, -number.as_tuple().exponent)
    return f"CAST('{number:f}' AS DECIMAL(38, {scale}))"


def _number_literal(value):
    text = str(value)
    if isinstance(value, float):
        text = format(Decimal(text), "f")
    if not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", text):
        _invalid("数值字段需要十进制筛选值。")
    number = Decimal(text)
    if len(number.as_tuple().digits) > 38 or number.as_tuple().exponent < -38:
        _invalid("数值筛选精度超过 38 位。")
    return _fixed_literal(number)


def _clause(item: Filter, kind: str) -> str:
    field, op, value = _identifier(item.field), item.operator, item.value
    if op in ("is_null", "not_null"):
        if value is not None:
            _invalid("空值筛选不能同时提供非空值。")
        return field + (" IS NULL" if op == "is_null" else " IS NOT NULL")
    if value is None:
        _invalid("请提供筛选值，或使用 is_null 筛选空值。")
    if op == "month":
        if kind != "date" or not isinstance(value, str):
            _invalid("按月筛选需要日期字段和 YYYY-MM。")
        return _between(field, _month_bounds(value))
    if kind == "number":
        literal = _number_literal(value)
    elif kind == "date":
        try:
            if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
                raise ValueError
        except ValueError:
            _invalid("日期筛选值应为有效的 YYYY-MM-DD。")
        literal = f"DATE '{value}'"
    else:
        if not isinstance(value, str) or "\x00" in value:
            _invalid("文本字段需要有效的字符串筛选值。")
        literal = "'" + value.replace("'", "''") + "'"
    return f"{field} {_OPERATORS[op]} {literal}"


def _decimal(value):
    return Decimal(str(value))


def _rate(change, base):
    if change is None or not _decimal(base):
        return None
    return float(change / _decimal(base))


class Analysis:
    """One request on a single locked snapshot, with the checked SQL for each step."""

    def __init__(self, schema, query):
        self.types = {c.name: PUBLIC_TYPES[c.type] for c in schema.columns}
        self.query = query
        self.statements = []
        self.warnings = []
        self.deadline = monotonic() + database.TIMEOUT_SECONDS

    def _run(self, sql):
        result = self.query(sql, deadline=self.deadline)
        self.statements.append(result["sql"])
        return result["rows"]

    def _kind(self, field):
        if field not in self.types:
            raise DataError("NO_SUCH_FIELD", "指定字段不存在，请根据所选数据表的列名重新选择。")
        return self.types[field]

    def available_months(self, field: str) -> list[str]:
        """Resolve a partial month locally, on the same snapshot and query budget."""
        if self._kind(field) != "date":
            _invalid("请选择日期字段。")
        column = _identifier(field)
        rows = self._run(
            f"SELECT DISTINCT CAST(DATE_TRUNC('month', {column}) AS DATE) "
            f"FROM sales WHERE {column} IS NOT NULL ORDER BY 1 DESC"
        )
        return [row[0][:7] for row in rows]

    def _metric(self, request: MetricInput):
        if request.measure is None:
            if request.operation != "count":
                _invalid("该统计操作需要指定数值字段。")
            column = "*"
        else:
            kind = self._kind(request.measure)
            if request.operation != "count" and kind != "number":
                raise DataError("UNSUPPORTED_FIELD", "该统计操作仅支持数值字段。")
            column = _identifier(request.measure)
        filters = [_clause(f, self._kind(f.field)) for f in request.filters]
        return column, f"{request.operation.upper()}({column})", filters

    def drilldown(self, request: DrilldownInput):
        column, metric, filters = self._metric(request)
        groups = request.group_by
        if len(set(groups)) != len(groups):
            _invalid("分组字段不能重复。")
        if request.month_field is not None and request.month_field not in groups:
            _invalid("按月分组的日期列必须在 group_by 中。")
        expressions = []
        for field in groups:
            kind = self._kind(field)
            expr = _identifier(field)
            if field == request.month_field:
                if kind != "date":
                    _invalid("按月分组需要日期字段。")
                expr = f"CAST(DATE_TRUNC('month', {expr}) AS DATE) AS {expr}"
            expressions.append(expr)
        where = " WHERE " + " AND ".join(filters) if filters else ""
        positions = ", ".join(str(i + 1) for i in range(len(groups)))
        if request.month_field is not None:
            month_position = groups.index(request.month_field) + 1
            order_parts = [f"{month_position} ASC NULLS LAST"]
            order_parts.extend(
                f"{i + 1} ASC NULLS LAST"
                for i, name in enumerate(groups)
                if name != request.month_field
            )
            order_parts.append(f"{len(groups) + 1} DESC NULLS LAST")
            order_by = ", ".join(order_parts)
        else:
            order_by = f"{len(groups) + 1} DESC NULLS LAST, {positions}"
        label = "value"
        while label in groups:
            label += "_"
        rows = self._run(
            f'SELECT {", ".join(expressions)}, {metric} AS "{label}", COUNT(*), COUNT({column}) '
            f"FROM sales{where} GROUP BY {positions} ORDER BY {order_by}"
        )
        missing = sum(row[-2] - row[-1] for row in rows)
        if missing:
            self.warnings.append(f"指标字段有 {missing} 个空值，统计时已排除。")
        return {"columns": [*groups, label], "rows": [row[:-2] for row in rows],
                "row_count": sum(row[-2] for row in rows), "missing_count": missing,
                "sql": self.statements[-1], "message": "" if rows else "该查询条件下无数据。"}

    def overview(self, request: AnalysisInput):
        total = self._run("SELECT COUNT(*) FROM sales")[0][0]
        unique = self._run("SELECT COUNT(*) FROM (SELECT DISTINCT * FROM sales) AS d")[0][0]
        fields = []
        # Bound the size of each SELECT even with 128-character quoted column names.
        names = list(self.types)
        for start in range(0, len(names), 5):
            batch = names[start:start + 5]
            expressions = []
            for name in batch:
                col = _identifier(name)
                expressions.extend([f"COUNT({col})", f"COUNT(DISTINCT {col})"])
                if self.types[name] in ("date", "number"):
                    expressions.extend([f"MIN({col})", f"MAX({col})"])
                if self.types[name] == "number":
                    expressions.extend([f"SUM({col})", f"AVG({col})"])
            values = iter(self._run(f'SELECT {", ".join(expressions)} FROM sales')[0])
            for name in batch:
                kind = self.types[name]
                count, distinct = next(values), next(values)
                field = {"name": name, "type": kind, "non_null_count": count,
                         "missing_count": total - count, "missing_rate": (total - count) / total,
                         "distinct_count": distinct}
                if kind in ("date", "number"):
                    field.update(min=next(values), max=next(values))
                if kind == "number":
                    field.update(sum=next(values), mean=next(values))
                    field["histogram"] = self._histogram(field)
                fields.append(field)
        return {"row_count": total, "duplicate_count": total - unique,
                  "duplicate_rate": (total - unique) / total, **describe(fields, total, total - unique)}

    def _histogram(self, field):
        low, high = _decimal(field["min"]), _decimal(field["max"])
        if low == high:
            return [{"lower": field["min"], "upper": field["max"], "count": field["non_null_count"]}]
        edges = [low + (high - low) * i / 10 for i in range(11)]
        # A bin edge may need 39 digits. For the strict '<' comparison, round it
        # up to the finest possible grid of this column, never to a DOUBLE.
        scale = min(38, 37 - max(abs(low), abs(high)).adjusted(),
                    max(0, *(-edge.as_tuple().exponent for edge in edges)))
        unit = Decimal(1).scaleb(-scale)
        thresholds = [edge.quantize(unit, rounding=ROUND_CEILING) for edge in edges[1:-1]]
        cases = " ".join(f"WHEN v < {_fixed_literal(x)} THEN {i}" for i, x in enumerate(thresholds))
        col = _identifier(field["name"])
        counts = dict(self._run(
            f"SELECT CASE {cases} ELSE 9 END, COUNT(*) FROM "
            f"(SELECT {col} AS v FROM sales) AS t WHERE v IS NOT NULL GROUP BY 1"
        ))
        return [{"lower": database.result_cell(a), "upper": database.result_cell(b), "count": counts.get(i, 0)}
                for i, (a, b) in enumerate(zip(edges, edges[1:]))]

    def compare(self, request: ComparisonInput):
        column, metric, filters = self._metric(request)
        if isinstance(request, ContributionInput):
            self._kind(request.dimension)
        if self._kind(request.date_field) != "date":
            _invalid("对比时间列需要是已识别的日期字段。")
        if any(f.field == request.date_field for f in request.filters):
            _invalid("请用 month 指定比较月份，不能再筛选同一日期列。")
        day = _identifier(request.date_field)
        base = _month_bounds(request.month, -1 if request.comparison == "mom" else -12)
        current = _month_bounds(request.month)
        conditions = [_between(day, bounds) for bounds in (base, current)]
        stats = ", ".join(
            f"{expr} FILTER (WHERE {condition})"
            for condition in conditions for expr in ("COUNT(*)", f"COUNT({column})", metric)
        )
        where = " WHERE " + " AND ".join(filters) if filters else ""
        row = self._run(f"SELECT {stats}, COUNT(*) - COUNT({day}) FROM sales{where}")[0]
        if row[-1]:
            self.warnings.append(f"筛选后有 {row[-1]} 行日期为空，无法归入月份。")
        periods = []
        for label, bounds, (count, valid, value) in (
            ("基期", base, row[:3]), ("本期", current, row[3:6])
        ):
            if not count:
                self.warnings.append(f"{label}无记录，无法计算变化量和变化率。")
                value = None
            elif valid < count:
                self.warnings.append(f"{label}指标有 {count-valid} 个空值，仅统计非空值。")
            periods.append({"start": bounds[0], "end": bounds[1], "row_count": count,
                            "missing_count": count - valid, "value": value})
        before, after = [period["value"] for period in periods]
        change = None
        if before is not None and after is not None:
            change = _decimal(after) - _decimal(before)
            if _decimal(before) == 0:
                self.warnings.append("基期为零，不计算变化率。")
        result = {"baseline": periods[0], "current": periods[1], "change": database.result_cell(change),
                  "change_rate": _rate(change, before)}
        if isinstance(request, ContributionInput):
            dimension = _identifier(request.dimension)
            result["columns"] = [request.dimension, "baseline", "current", "change", "contribution_rate"]
            result["rows"] = []
            if change is not None:
                filters.append(f"({conditions[0]} OR {conditions[1]})")
                groups = self._run(f'SELECT {dimension}, {stats} FROM sales WHERE '
                                   f'{" AND ".join(filters)} GROUP BY 1 ORDER BY 1')
                result["rows"] = self._contributions(groups, change)
            else:
                self.warnings.append("至少一期无有效指标，无法拆分变化。")
        return result

    def _contributions(self, groups, total):
        # Only an absent category within an observed month has an additive identity.
        ranked = []
        has_absent = False
        for key, n0, _, before, n1, _, after in groups:
            if (n0 and before is None) or (n1 and after is None):
                raise DataError("NOT_ANALYZABLE", "部分分组的指标全部为空，无法可靠拆分变化，请检查缺失值。")
            has_absent |= not n0 or not n1
            delta = (_decimal(after) if n1 else 0) - (_decimal(before) if n0 else 0)
            ranked.append((delta, [key, before if n0 else None, after if n1 else None,
                                   database.result_cell(delta), _rate(delta, total)]))
        if has_absent:
            self.warnings.append("仅一期出现的分组，缺席侧显示为空，计算差额时按零贡献处理。")
        if not total:
            self.warnings.append("总变化为零，不计算贡献率。")
        ranked.sort(key=lambda pair: abs(pair[0]), reverse=True)
        return [row for _, row in ranked]
