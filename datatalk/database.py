"""One private in-memory database for the current upload. No filename enters SQL."""

import csv
from datetime import date
from decimal import Decimal
from io import StringIO
from itertools import islice
import json
import math
from threading import Timer
from time import monotonic

import duckdb

from .errors import DataError
from .ingestion import SalesFile
from .policy import PolicyWarden, denied

TIMEOUT_SECONDS = 10.0
MAX_ROWS = 1000
MAX_RESULT_BYTES = 2 * 1024 * 1024
_CONFIG = {
    "memory_limit": "128MB", "threads": "1", "max_temp_directory_size": "0B",
    "enable_external_access": "false", "python_enable_replacements": "false",
    "autoinstall_known_extensions": "false", "autoload_known_extensions": "false",
}


def _resource_error() -> DataError:
    return DataError("RESOURCE_EXCEEDED", "查询或数据超过资源限制，请减少数据量或缩小查询范围。")


def _load(db: duckdb.DuckDBPyConnection, data: SalesFile) -> None:
    # Only fixed type names and quoted aliases occur in the DDL. Bind all CSV values.
    fields, aliases = [], []
    for i, column in enumerate(data.schema.columns):
        dtype = column.type
        if dtype == "DECIMAL":
            dtype = f"DECIMAL(38,{data.decimal_scales[i]})"
        fields.append(f"c{i} {dtype}")
        name = column.name.replace('"', '""')
        aliases.append(f'c{i} AS "{name}"')
    db.execute("CREATE TABLE _orders (" + ", ".join(fields) + ")")
    insert = "INSERT INTO _orders SELECT " + ", ".join(["unnest(?::VARCHAR[])"] * len(fields))
    reader = csv.reader(StringIO(data.text, newline=""), strict=True)
    next(reader)
    rows = (row for row in reader if row)
    while batch := list(islice(rows, min(8192, 65536 // len(fields)))):
        values = [[v if v.strip() else None for v in col] for col in zip(*batch)]
        db.execute(insert, values)
    db.execute("CREATE VIEW sales AS SELECT " + ", ".join(aliases) + " FROM _orders")
    db.execute("SET lock_configuration = true")


def open_database(data: SalesFile) -> duckdb.DuckDBPyConnection:
    db = None
    try:
        db = duckdb.connect(":memory:", config=_CONFIG)
        _load(db, data)
        return db
    except duckdb.Error as exc:
        if db is not None:
            db.close()
        if isinstance(exc, duckdb.OutOfMemoryException):
            raise _resource_error() from None
        raise DataError("INVALID_ARGUMENT", "数据导入失败，请检查数字精度、日期和列格式。") from None


def result_cell(value):
    """Serialize a SQL or derived value without losing large fixed-point numbers."""
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        # Avoid silently rounding long fixed-point values in the browser.
        if len(value.as_tuple().digits) > 15:
            return str(value)
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, int) and abs(value) > 2**53 - 1:
        return str(value)
    if isinstance(value, float) and not math.isfinite(value):
        raise DataError("EXECUTION_ERROR", "计算产生了无效数值，请检查分母和计算范围。")
    return value


def _read_result(cursor, deadline: float) -> tuple[list[str], list[list]]:
    columns = [field[0] for field in cursor.description]
    size = len(json.dumps(columns, ensure_ascii=False).encode("utf-8")) + 2
    rows = []
    while (record := cursor.fetchone()) is not None:
        if monotonic() >= deadline:
            raise _timeout()
        if len(rows) >= MAX_ROWS:
            raise _resource_error()
        row = [result_cell(value) for value in record]
        size += len(json.dumps(row, ensure_ascii=False).encode("utf-8")) + 2
        if size > MAX_RESULT_BYTES:
            raise _resource_error()
        rows.append(row)
    return columns, rows


def _timeout() -> DataError:
    return DataError("TIMEOUT", "查询超时，请缩小查询范围后重试。", 408)


def _execute_checked(db: duckdb.DuckDBPyConnection, sql: str, deadline: float | None = None):
    # The caller serializes access, so an interrupt can never target another query.
    statements = db.extract_statements(sql)
    if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
        raise denied()
    now = monotonic()
    deadline = now + TIMEOUT_SECONDS if deadline is None else min(deadline, now + TIMEOUT_SECONDS)
    if deadline <= now:
        raise _timeout()
    timer = Timer(deadline - now, db.interrupt)
    db.execute("BEGIN TRANSACTION READ ONLY")
    try:
        timer.start()
        cursor = db.execute(statements[0])
        result = _read_result(cursor, deadline)
        if monotonic() >= deadline:
            raise _timeout()
        return result
    finally:
        timer.cancel()
        timer.join()
        db.execute("ROLLBACK")


def query(db: duckdb.DuckDBPyConnection, sql: str, filename: str, *, deadline: float | None = None) -> dict:
    checked = PolicyWarden.validate_sql(sql)
    try:
        columns, rows = _execute_checked(db, checked, deadline)
    except duckdb.InterruptException:
        raise _timeout() from None
    except duckdb.OutOfMemoryException:
        raise _resource_error() from None
    except duckdb.PermissionException:
        raise denied() from None
    except (duckdb.Error, ValueError, OverflowError, TypeError):
        # Never propagate DuckDB messages: a conversion error can contain a full data value.
        raise DataError("EXECUTION_ERROR", "查询执行失败，请核对字段名、类型及聚合条件。") from None
    return {"status": "success", "sql": checked, "columns": columns, "rows": rows,
            "source": filename, "message": "" if rows else "该查询条件下无数据。"}
