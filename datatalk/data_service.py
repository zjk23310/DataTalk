"""Single-user, single-process data interface for the question handler."""

from threading import Lock
from uuid import uuid4

from .errors import DataError
from .ingestion import SalesFile, parse_csv
from .sql_generator import TableSchema

_lock = Lock()
_current: tuple[str, SalesFile] | None = None


def upload_csv(filename: str, content: bytes) -> dict:
    """Publish only a fully validated file. A failed upload leaves the old file usable."""
    global _current
    data = parse_csv(filename, content)
    file_id = uuid4().hex
    with _lock:
        _current = (file_id, data)
    return data.metadata(file_id)


def _get_file(file_id: str) -> SalesFile:
    with _lock:
        if _current is None or _current[0] != file_id:
            raise DataError("INVALID_ARGUMENT", "文件不存在或已失效，请重新上传。", 404)
        return _current[1]


def get_schema(file_id: str) -> TableSchema:
    """Only schema metadata belongs in A's model request."""
    return _get_file(file_id).schema
