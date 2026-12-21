"""Prepare a monthly series using the existing bounded, read-only query path."""

from decimal import Decimal, InvalidOperation

from .data_service import execute_query, get_schema
from .errors import DataError
from .forecast import ForecastError, forecast_monthly


def _field(schema, name, label):
    if not isinstance(name, str) or not name:
        raise DataError("INVALID_ARGUMENT", f"请指定{label}。")
    column = next((col for col in schema.columns if col.name == name), None)
    if column is None:
        raise DataError("NO_SUCH_FIELD", f"指定的{label}不存在。")
    return column


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def forecast_csv_monthly(
    file_id: str, *, date_field: str, value_field: str, aggregation: str,
    periods: int = 3, method: str = "auto", window: int = 3,
) -> dict:
    """Forecast one uploaded CSV, using all rows and an explicit sum/avg metric.

    The caller must confirm the dataset covers full months and that its rows,
    units and business scope are suitable for aggregation. Null dates/values
    are rejected instead of being silently excluded from the monthly series.
    """
    if not isinstance(aggregation, str) or aggregation not in ("sum", "avg"):
        raise DataError("INVALID_ARGUMENT", "统计口径必须明确指定为 sum（求和）或 avg（平均值）。")
    schema = get_schema(file_id)
    date = _field(schema, date_field, "日期字段")
    value = _field(schema, value_field, "数值字段")
    if date.type != "DATE":
        raise DataError("UNSUPPORTED_FIELD", "日期字段必须是已识别的 DATE 类型（YYYY-MM-DD）。")
    if value.type not in ("INTEGER", "DECIMAL"):
        raise DataError("UNSUPPORTED_FIELD", "数值字段必须是已识别的数值类型。")

    date_sql, value_sql = _quoted(date.name), _quoted(value.name)
    function = "SUM" if aggregation == "sum" else "AVG"
    sql = (
        f"SELECT STRFTIME({date_sql}, '%Y-%m') AS month, "
        f"{function}({value_sql}) AS value, COUNT(*) AS row_count, "
        f"COUNT({value_sql}) AS valid_count FROM sales GROUP BY 1 ORDER BY 1"
    )
    result = execute_query(file_id, sql)
    series = []
    for month, amount, row_count, valid_count in result["rows"]:
        if month is None:
            raise DataError("INVALID_ARGUMENT", "日期字段存在空值，无法确定记录所属月份。")
        if row_count != valid_count or amount is None:
            raise DataError("INVALID_ARGUMENT", f"{month} 的数值字段存在空值，请先处理缺失数据。")
        try:
            # The query layer preserves high-precision numeric cells as strings.
            numeric = Decimal(amount) if isinstance(amount, str) else amount
        except InvalidOperation:
            raise DataError("EXECUTION_ERROR", "月度汇总结果不是有效数值。") from None
        series.append((month, numeric))

    try:
        prediction = forecast_monthly(series, periods=periods, method=method, window=window)
    except ForecastError as exc:
        raise DataError("INVALID_ARGUMENT", str(exc)) from None
    return {
        "source": result["source"],
        "date_field": date.name,
        "value_field": value.name,
        "aggregation": aggregation,
        "scope": "all_rows",
        "sql": result["sql"],
        "monthly_series": [{"month": row[0], "value": row[1], "row_count": row[2]}
                           for row in result["rows"]],
        "forecast": prediction,
    }
