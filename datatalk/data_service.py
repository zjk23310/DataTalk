"""Single-user, single-process data interface for the question handler."""

from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from threading import Lock
from uuid import uuid4

import duckdb
import sqlglot
from sqlglot import exp

from .database import open_database, query
from .errors import DataError
from .ingestion import parse_file
from .sql_generator import TableSchema


@dataclass(frozen=True)
class _Dataset:
    file_id: str
    filename: str
    schema: TableSchema
    db: duckdb.DuckDBPyConnection


_lock = Lock()
_current: _Dataset | None = None


def upload_file(
    filename: str, content: bytes, *, sheet: str | None = None, persist=None,
) -> dict:
    """Publish only a fully validated CSV/Excel file.

    A failed upload leaves the old file usable.
    """
    global _current
    with _lock:
        data = parse_file(filename, content, sheet=sheet)
        file_id = uuid4().hex
        db = open_database(data)
        if persist is not None:
            try:
                persist(file_id, data.metadata(file_id), content)
            except Exception:
                db.close()
                raise
        if _current:
            _current.db.close()
        _current = _Dataset(file_id, data.filename, data.schema, db)
    return data.metadata(file_id)


def upload_csv(filename: str, content: bytes, *, persist=None) -> dict:
    """Backward-compatible CSV-only upload helper used by existing tests."""
    return upload_file(filename, content, persist=persist)


def activate_file(
    file_id: str, filename: str, content: bytes, *, sheet: str | None = None,
) -> None:
    """Load a persisted CSV/Excel file into the single runtime slot."""
    global _current
    with _lock:
        if _current is not None and _current.file_id == file_id:
            return
        data = parse_file(filename, content, sheet=sheet)
        db = open_database(data)
        if _current:
            _current.db.close()
        _current = _Dataset(file_id, data.filename, data.schema, db)


def _get_file(file_id: str) -> _Dataset:
    """Caller holds _lock for the lifetime of the database operation."""
    if _current is None or _current.file_id != file_id:
        raise DataError("INVALID_ARGUMENT", "文件不存在或已失效，请重新上传。", 404)
    return _current


def get_schema(file_id: str) -> TableSchema:
    """Only schema metadata belongs in A's model request."""
    with _lock:
        return _get_file(file_id).schema


def execute_query(file_id: str, sql: str) -> dict:
    """Execute a model proposal or repair through exactly the same policy."""
    with _lock:
        data = _get_file(file_id)
        return query(data.db, sql, data.filename)


def normalize_filter_literals(file_id: str, sql: str) -> str:
    """Normalize category aliases only when the literal is absent from the data.

    A question such as “华东地区” can be written as “华东” in the data, while
    another dataset may legitimately contain both values. Never rewrite unless
    the exact literal is absent and the stripped value exists.
    """
    suffix_columns = {"销售地区": "地区", "商品类别": "类别"}
    with _lock:
        data = _get_file(file_id)
        try:
            tree = sqlglot.parse_one(sql, read="duckdb")
        except Exception:
            return sql
        cache: dict[str, set[str]] = {}

        def values(column: str) -> set[str]:
            if column not in cache:
                quoted = column.replace('"', '""')
                cursor = data.db.execute(
                    f'SELECT DISTINCT "{quoted}" FROM "sales" '
                    f'WHERE "{quoted}" IS NOT NULL LIMIT 5000'
                )
                cache[column] = {str(row[0]) for row in cursor.fetchall()}
            return cache[column]

        changed = False

        def normalize(column_node, literal_node) -> None:
            nonlocal changed
            if not isinstance(column_node, exp.Column) or not isinstance(literal_node, exp.Literal):
                return
            suffix = suffix_columns.get(column_node.name)
            if not suffix or not literal_node.is_string:
                return
            value = literal_node.this
            if not isinstance(value, str) or not value.endswith(suffix) or len(value) <= len(suffix):
                return
            stripped = value[:-len(suffix)]
            existing = values(column_node.name)
            if value not in existing and stripped in existing:
                literal_node.set("this", stripped)
                changed = True

        for node in tree.find_all(exp.EQ):
            normalize(node.this, node.expression)
            normalize(node.expression, node.this)
        for node in tree.find_all(exp.In):
            for literal in node.expressions:
                normalize(node.this, literal)
        return tree.sql(dialect="duckdb") if changed else sql


@contextmanager
def analysis_source(store, session_id: str | None, file_id: str):
    """Serialize file reads and pin a verified snapshot without replacing the question file."""
    with _lock:
        if session_id is None:
            # Before the first chat, only the active file may be profiled.
            _get_file(file_id)
        else:
            session = store.get_session_file(session_id)
            if session is None:
                raise DataError("INVALID_ARGUMENT", "会话不存在或已删除。", 404)
            if not any(f["file_id"] == file_id for f in session["files"]):
                raise DataError("INVALID_ARGUMENT", "所选数据表不属于当前会话。", 409)
        record, content = store.read_file(file_id)
        if _current is not None and _current.file_id == file_id:
            yield record, _current.schema, partial(query, _current.db, filename=_current.filename)
            return
        data = parse_file(record["filename"], content, sheet=record.get("sheet"))
        db = open_database(data)
        try:
            yield record, data.schema, partial(query, db, filename=data.filename)
        finally:
            db.close()
