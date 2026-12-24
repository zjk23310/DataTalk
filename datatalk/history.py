"""SQLite index and persistent data files for single-user history sessions."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from threading import Lock
from uuid import uuid4

from .errors import DataError
from .overview import suggested_questions

CLARIFICATION_TTL_SECONDS = 15 * 60
MAX_SESSION_FILES = 20
MAX_SESSION_MB = 100
MAX_SESSION_BYTES = MAX_SESSION_MB * 1024 * 1024
MAX_REPORT_ITEMS = 20
MAX_REPORT_BYTES = 10 * 1024 * 1024
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    file_id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    row_count INTEGER NOT NULL,
    columns_json TEXT NOT NULL,
    warnings_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    format TEXT NOT NULL DEFAULT 'csv',
    sheet TEXT,
    sheets_json TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    file_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    current_context_message_id TEXT,
    FOREIGN KEY (file_id) REFERENCES files(file_id)
);

CREATE TABLE IF NOT EXISTS session_files (
    session_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    position INTEGER NOT NULL CHECK (position >= 0),
    created_at TEXT NOT NULL,
    PRIMARY KEY (session_id, position),
    UNIQUE (session_id, file_id),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE,
    FOREIGN KEY (file_id) REFERENCES files(file_id)
);

CREATE TABLE IF NOT EXISTS messages (
    message_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    question TEXT NOT NULL,
    status TEXT NOT NULL,
    clarification_id TEXT UNIQUE,
    clarification_rule TEXT,
    clarification_question TEXT,
    clarification_options_json TEXT,
    clarification_expires_at TEXT,
    clarification_file_id TEXT,
    file_id TEXT,
    pending_plan_json TEXT,
    answers_json TEXT,
    context_json TEXT,
    question_context_json TEXT,
    result_json TEXT,
    error_code TEXT,
    error_message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, created_at);
CREATE INDEX IF NOT EXISTS idx_sessions_updated ON sessions(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_session_files_file ON session_files(file_id);

CREATE TABLE IF NOT EXISTS reports (
    report_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    item_count INTEGER NOT NULL,
    items_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_reports_updated ON reports(updated_at DESC);
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="microseconds")


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def file_position_label(position: int) -> str:
    if position == 0:
        return "第一份数据表"
    if position == 1:
        return "第二份数据表"
    return f"第{position + 1}份数据表"


class HistoryStore:
    """One SQLite database plus a directory of raw data files."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.db_path = self.root / "history.sqlite3"
        self.files_dir = self.root / "files"
        self.root.mkdir(parents=True, exist_ok=True)
        self.files_dir.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        self._migrate_file_columns()
        self._migrate_session_files_table()
        self._migrate_session_columns()
        self._migrate_message_columns()
        self._migrate_session_files()
        self._recover_interrupted_messages()

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.db_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _init_schema(self) -> None:
        with self._connect() as connection:
            connection.executescript(_SCHEMA)

    def _migrate_file_columns(self) -> None:
        with self._connect() as connection:
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(files)").fetchall()
            }
            if "format" not in columns:
                connection.execute("ALTER TABLE files ADD COLUMN format TEXT NOT NULL DEFAULT 'csv'")
            if "sheet" not in columns:
                connection.execute("ALTER TABLE files ADD COLUMN sheet TEXT")
            if "sheets_json" not in columns:
                connection.execute("ALTER TABLE files ADD COLUMN sheets_json TEXT")

    def _migrate_session_files_table(self) -> None:
        """Older databases limited position to 0/1 through a CHECK constraint."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'session_files'",
            ).fetchone()
            if row is None:
                return
            sql = row["sql"] or ""
            if "position IN (0, 1)" not in sql and "position IN (0,1)" not in sql:
                return
            connection.execute("ALTER TABLE session_files RENAME TO session_files_legacy")
            connection.execute(
                "CREATE TABLE session_files ("
                "session_id TEXT NOT NULL, file_id TEXT NOT NULL, "
                "position INTEGER NOT NULL CHECK (position >= 0), created_at TEXT NOT NULL, "
                "PRIMARY KEY (session_id, position), UNIQUE (session_id, file_id), "
                "FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE, "
                "FOREIGN KEY (file_id) REFERENCES files(file_id))"
            )
            connection.execute(
                "INSERT INTO session_files (session_id, file_id, position, created_at) "
                "SELECT session_id, file_id, position, created_at FROM session_files_legacy"
            )
            connection.execute("DROP TABLE session_files_legacy")
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_session_files_file ON session_files(file_id)"
            )

    def _migrate_session_columns(self) -> None:
        with self._connect() as connection:
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(sessions)").fetchall()
            }
            if "current_context_message_id" not in columns:
                connection.execute("ALTER TABLE sessions ADD COLUMN current_context_message_id TEXT")

    def _migrate_message_columns(self) -> None:
        with self._connect() as connection:
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(messages)").fetchall()
            }
            for name in ("clarification_file_id", "file_id", "context_json", "question_context_json"):
                if name not in columns:
                    connection.execute(f"ALTER TABLE messages ADD COLUMN {name} TEXT")

    def _migrate_session_files(self) -> None:
        # Earlier databases only stored the primary file on sessions.file_id.
        with self._connect() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO session_files (session_id, file_id, position, created_at) "
                "SELECT s.session_id, s.file_id, 0, s.created_at FROM sessions s "
                "WHERE EXISTS (SELECT 1 FROM files f WHERE f.file_id = s.file_id)"
            )

    def _recover_interrupted_messages(self) -> None:
        # Only initial planning left a message in 'pending'. A new process means
        # no request can still be working on it.
        with self._connect() as connection:
            connection.execute(
                "UPDATE messages SET status = 'error', error_code = ?, error_message = ?, "
                "updated_at = ? WHERE status = 'pending'",
                ("DEPENDENCY_UNAVAILABLE", "上次分析任务未完成，请重新提问。", _iso(_now())),
            )

    def _file_path(self, file_id: str, file_format: str = "csv") -> Path:
        if not isinstance(file_id, str) or not _ID_RE.fullmatch(file_id):
            raise DataError("INVALID_ARGUMENT", "文件标识无效。")
        if file_format not in ("csv", "xlsx"):
            raise DataError("INVALID_ARGUMENT", "文件格式无效。")
        suffix = ".xlsx" if file_format == "xlsx" else ".csv"
        return self.files_dir / f"{file_id}{suffix}"

    def save_upload(self, file_id: str, metadata: dict, content: bytes) -> None:
        """Persist the raw source file and its public metadata after a successful upload."""
        file_format = metadata.get("format", "csv")
        path = self._file_path(file_id, file_format)
        temp_path = self.files_dir / f".{file_id}.{uuid4().hex}.tmp"
        now = _iso(_now())
        digest = hashlib.sha256(content).hexdigest()
        try:
            temp_path.write_bytes(content)
            with self._connect() as connection:
                connection.execute(
                    "INSERT INTO files (file_id, filename, sha256, size_bytes, row_count, "
                    "columns_json, warnings_json, created_at, format, sheet, sheets_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        file_id,
                        metadata.get("filename", ""),
                        digest,
                        len(content),
                        int(metadata.get("row_count", 0)),
                        json.dumps(metadata.get("columns", []), ensure_ascii=False),
                        json.dumps(metadata.get("warnings", []), ensure_ascii=False),
                        now,
                        file_format,
                        metadata.get("sheet"),
                        json.dumps(metadata.get("sheets", []), ensure_ascii=False),
                    ),
                )
            try:
                os.replace(temp_path, path)
            except OSError as exc:
                temp_path.unlink(missing_ok=True)
                with self._connect() as connection:
                    connection.execute("DELETE FROM files WHERE file_id = ?", (file_id,))
                raise DataError(
                    "DEPENDENCY_UNAVAILABLE", "保存上传文件失败，请检查服务器存储目录。", 503,
                ) from exc
        except DataError:
            temp_path.unlink(missing_ok=True)
            raise
        except sqlite3.IntegrityError as exc:
            temp_path.unlink(missing_ok=True)
            raise DataError("INVALID_ARGUMENT", "文件标识冲突，请重新上传。", 409) from exc
        except (OSError, sqlite3.Error) as exc:
            temp_path.unlink(missing_ok=True)
            raise DataError(
                "DEPENDENCY_UNAVAILABLE", "保存上传文件失败，请检查服务器存储目录。", 503,
            ) from exc

    def get_file(self, file_id: str) -> dict | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM files WHERE file_id = ?", (file_id,)).fetchone()
        return self._file_record(row) if row is not None else None

    def _file_record(self, row: sqlite3.Row) -> dict:
        return {
            "file_id": row["file_id"],
            "filename": row["filename"],
            "sha256": row["sha256"],
            "size_bytes": row["size_bytes"],
            "row_count": row["row_count"],
            "columns": json.loads(row["columns_json"]),
            "warnings": json.loads(row["warnings_json"]),
            "created_at": row["created_at"],
            "format": row["format"] or "csv",
            "sheet": row["sheet"],
            "sheets": self._json(row["sheets_json"], []),
        }

    @staticmethod
    def _internal_file(row: sqlite3.Row, position: int) -> dict:
        return {
            "file_id": row["file_id"],
            "filename": row["filename"],
            "sha256": row["sha256"],
            "size_bytes": row["size_bytes"],
            "row_count": row["row_count"],
            "columns": json.loads(row["columns_json"]),
            "warnings": json.loads(row["warnings_json"]),
            "created_at": row["created_at"],
            "format": row["format"] or "csv",
            "sheet": row["sheet"],
            "sheets": HistoryStore._json(row["sheets_json"], []),
            "position": position,
            "role": "primary" if position == 0 else "secondary",
        }

    def _session_file_records(self, connection, session_id: str) -> list[dict]:
        rows = connection.execute(
            "SELECT sf.position, f.file_id, f.filename, f.sha256, f.size_bytes, "
            "f.row_count, f.columns_json, f.warnings_json, f.created_at, "
            "f.format, f.sheet, f.sheets_json "
            "FROM session_files sf JOIN files f ON f.file_id = sf.file_id "
            "WHERE sf.session_id = ? ORDER BY sf.position ASC",
            (session_id,),
        ).fetchall()
        if rows:
            return [self._internal_file(row, row["position"]) for row in rows]
        # Fallback for a database that somehow has no association row yet.
        row = connection.execute(
            "SELECT s.file_id, f.filename, f.sha256, f.size_bytes, f.row_count, "
            "f.columns_json, f.warnings_json, f.created_at, f.format, f.sheet, f.sheets_json "
            "FROM sessions s JOIN files f ON f.file_id = s.file_id WHERE s.session_id = ?",
            (session_id,),
        ).fetchone()
        return [self._internal_file(row, 0)] if row is not None else []

    @staticmethod
    def _file_is_referenced(connection, file_id: str) -> bool:
        row = connection.execute(
            "SELECT (SELECT COUNT(*) FROM session_files WHERE file_id = ?) + "
            "(SELECT COUNT(*) FROM sessions WHERE file_id = ?)",
            (file_id, file_id),
        ).fetchone()
        return bool(row[0])

    def _session_files_public(self, records: list[dict], *, verify_hash: bool) -> dict:
        files = [self._public_file(record, self.file_status(record, verify_hash=verify_hash))
                 for record in records]
        primary = files[0] if files else None
        messages = []
        for item in files:
            if not item["available"]:
                label = file_position_label(item["position"])
                messages.append(f"{label}（{item['filename']}）：{item['message']}")
        return {
            "files": files,
            "file": primary,
            "files_available": bool(files) and all(item["available"] for item in files),
            "files_message": "；".join(messages),
            "file_count": len(files),
            "total_size_bytes": sum(int(item.get("size_bytes") or 0) for item in files),
            "max_files": MAX_SESSION_FILES,
            "max_bytes": MAX_SESSION_BYTES,
        }

    def file_status(self, record: dict, *, verify_hash: bool = False) -> dict:
        try:
            path = self._file_path(record["file_id"], record.get("format", "csv"))
        except DataError:
            return {"available": False, "message": "关联的数据文件标识无效，无法继续分析。", "reason": "invalid"}
        if not path.is_file():
            return {
                "available": False,
                "message": "关联的数据文件缺失，无法继续分析，请重新上传该文件。",
                "reason": "missing",
            }
        try:
            stat = path.stat()
        except OSError:
            return {
                "available": False,
                "message": "关联的数据文件无法读取，请重新上传该文件。",
                "reason": "unreadable",
            }
        if stat.st_size != record["size_bytes"]:
            return {
                "available": False,
                "message": "关联的数据文件大小已变化，无法继续分析，请重新上传该文件。",
                "reason": "changed",
            }
        if verify_hash:
            try:
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                return {
                    "available": False,
                    "message": "关联的数据文件无法读取，请重新上传该文件。",
                    "reason": "unreadable",
                }
            if digest != record["sha256"]:
                return {
                    "available": False,
                    "message": "关联的数据文件内容已变化或损坏，无法继续分析，请重新上传该文件。",
                    "reason": "changed",
                }
        return {"available": True, "message": "", "reason": ""}

    def read_file(self, file_id: str) -> tuple[dict, bytes]:
        record = self.get_file(file_id)
        if record is None:
            raise DataError("INVALID_ARGUMENT", "数据文件记录不存在，请重新上传。", 404)
        try:
            content = self._file_path(file_id, record.get("format", "csv")).read_bytes()
        except FileNotFoundError:
            raise DataError(
                "INVALID_ARGUMENT", "关联的数据文件缺失，无法继续分析，请重新上传该文件。", 404,
            ) from None
        except OSError:
            raise DataError(
                "INVALID_ARGUMENT", "关联的数据文件无法读取，请重新上传该文件。", 409,
            ) from None
        if len(content) != record["size_bytes"] or hashlib.sha256(content).hexdigest() != record["sha256"]:
            raise DataError(
                "INVALID_ARGUMENT", "关联的数据文件内容已变化或损坏，无法继续分析，请重新上传该文件。", 409,
            )
        return record, content

    def create_session(self, file_id: str, title: str | None = None) -> dict:
        record = self.get_file(file_id)
        if record is None:
            raise DataError("INVALID_ARGUMENT", "文件不存在或尚未保存，请先上传 CSV 或 Excel 文件。", 404)
        status = self.file_status(record, verify_hash=True)
        if not status["available"]:
            raise DataError("INVALID_ARGUMENT", status["message"], 404 if status["reason"] == "missing" else 409)
        if int(record["size_bytes"]) > MAX_SESSION_BYTES:
            raise DataError(
                "RESOURCE_EXCEEDED",
                f"单个会话的文件总大小不能超过 {MAX_SESSION_MB} MB。",
                413,
            )
        now = _iso(_now())
        session_id = uuid4().hex
        session_title = (title or record["filename"]).strip()[:200] or record["filename"]
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO sessions (session_id, title, file_id, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (session_id, session_title, file_id, now, now),
            )
            connection.execute(
                "INSERT INTO session_files (session_id, file_id, position, created_at) "
                "VALUES (?, ?, 0, ?)",
                (session_id, file_id, now),
            )
        session = self.get_session(session_id, verify_hash=False)
        if session is None:
            raise DataError("DEPENDENCY_UNAVAILABLE", "创建历史会话失败，请稍后重试。", 503)
        return session

    def attach_file(self, session_id: str, file_id: str) -> dict:
        record = self.get_file(file_id)
        if record is None:
            raise DataError("INVALID_ARGUMENT", "文件不存在或尚未保存，请先上传 CSV。", 404)
        status = self.file_status(record, verify_hash=True)
        if not status["available"]:
            raise DataError("INVALID_ARGUMENT", status["message"], 404 if status["reason"] == "missing" else 409)
        now = _iso(_now())
        with self._connect() as connection:
            session = connection.execute(
                "SELECT session_id FROM sessions WHERE session_id = ?", (session_id,),
            ).fetchone()
            if session is None:
                raise DataError("INVALID_ARGUMENT", "历史会话不存在或已删除。", 404)
            rows = connection.execute(
                "SELECT sf.file_id, sf.position, f.size_bytes "
                "FROM session_files sf JOIN files f ON f.file_id = sf.file_id "
                "WHERE sf.session_id = ? ORDER BY sf.position",
                (session_id,),
            ).fetchall()
            if any(row["file_id"] == file_id for row in rows):
                raise DataError("INVALID_ARGUMENT", "该文件已关联到当前会话。", 409)
            if len(rows) >= MAX_SESSION_FILES:
                raise DataError(
                    "INVALID_ARGUMENT",
                    f"每个历史会话最多关联 {MAX_SESSION_FILES} 个数据表。",
                    409,
                )
            total_bytes = sum(int(row["size_bytes"]) for row in rows)
            if total_bytes + int(record["size_bytes"]) > MAX_SESSION_BYTES:
                raise DataError(
                    "RESOURCE_EXCEEDED",
                    f"会话文件总大小不能超过 {MAX_SESSION_MB} MB，请移除部分数据表后再试。",
                    413,
                )
            position = max((int(row["position"]) for row in rows), default=-1) + 1
            try:
                connection.execute(
                    "INSERT INTO session_files (session_id, file_id, position, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (session_id, file_id, position, now),
                )
            except sqlite3.IntegrityError as exc:
                raise DataError("INVALID_ARGUMENT", "文件关联冲突，请刷新会话后重试。", 409) from exc
            if position == 0:
                connection.execute(
                    "UPDATE sessions SET file_id = ?, updated_at = ? WHERE session_id = ?",
                    (file_id, now, session_id),
                )
            else:
                connection.execute(
                    "UPDATE sessions SET updated_at = ? WHERE session_id = ?", (now, session_id),
                )
        session = self.get_session(session_id, verify_hash=True)
        if session is None:
            raise DataError("DEPENDENCY_UNAVAILABLE", "关联文件失败，请稍后重试。", 503)
        return session

    def detach_file(self, session_id: str, file_id: str) -> dict:
        now = _iso(_now())
        with self._connect() as connection:
            session = connection.execute(
                "SELECT session_id FROM sessions WHERE session_id = ?", (session_id,),
            ).fetchone()
            if session is None:
                raise DataError("INVALID_ARGUMENT", "历史会话不存在或已删除。", 404)
            row = connection.execute(
                "SELECT position FROM session_files WHERE session_id = ? AND file_id = ?",
                (session_id, file_id),
            ).fetchone()
            if row is None:
                raise DataError("INVALID_ARGUMENT", "该文件未关联到当前会话。", 404)
            if row["position"] == 0:
                raise DataError(
                    "INVALID_ARGUMENT",
                    "第一份数据表不能单独移除；如需更换主文件，请删除会话后重新创建。",
                    409,
                )
            format_row = connection.execute(
                "SELECT format FROM files WHERE file_id = ?", (file_id,),
            ).fetchone()
            file_format = format_row["format"] if format_row is not None else "csv"
            connection.execute(
                "DELETE FROM session_files WHERE session_id = ? AND file_id = ?",
                (session_id, file_id),
            )
            remaining = connection.execute(
                "SELECT file_id, position FROM session_files WHERE session_id = ? ORDER BY position",
                (session_id,),
            ).fetchall()
            for index, item in enumerate(remaining):
                if int(item["position"]) != index:
                    connection.execute(
                        "UPDATE session_files SET position = ? WHERE session_id = ? AND file_id = ?",
                        (index, session_id, item["file_id"]),
                    )
            connection.execute(
                "UPDATE sessions SET updated_at = ? WHERE session_id = ?", (now, session_id),
            )
            current = connection.execute(
                "SELECT s.current_context_message_id, m.context_json FROM sessions s "
                "LEFT JOIN messages m ON m.message_id = s.current_context_message_id "
                "WHERE s.session_id = ?",
                (session_id,),
            ).fetchone()
            if current is not None and current["current_context_message_id"]:
                context = self._json(current["context_json"], {})
                if isinstance(context, dict) and context.get("file_id") == file_id:
                    connection.execute(
                        "UPDATE sessions SET current_context_message_id = NULL WHERE session_id = ?",
                        (session_id,),
                    )
            file_deleted = False
            if not self._file_is_referenced(connection, file_id):
                connection.execute("DELETE FROM files WHERE file_id = ?", (file_id,))
                file_deleted = True
        if file_deleted:
            try:
                self._file_path(file_id, file_format).unlink(missing_ok=True)
            except (OSError, DataError):
                pass
        session = self.get_session(session_id, verify_hash=True)
        if session is None:
            raise DataError("DEPENDENCY_UNAVAILABLE", "移除文件关联失败，请稍后重试。", 503)
        return {**session, "removed_file_id": file_id, "file_deleted": file_deleted}

    def list_sessions(self) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT s.session_id, s.title, s.created_at, s.updated_at, "
                "(SELECT COUNT(*) FROM messages m WHERE m.session_id = s.session_id) AS message_count, "
                "(SELECT m.question FROM messages m WHERE m.session_id = s.session_id "
                " ORDER BY m.created_at DESC, m.rowid DESC LIMIT 1) AS last_question "
                "FROM sessions s ORDER BY s.updated_at DESC, s.rowid DESC"
            ).fetchall()
            file_map = {
                row["session_id"]: self._session_file_records(connection, row["session_id"])
                for row in rows
            }
        sessions = []
        for row in rows:
            info = self._session_files_public(file_map[row["session_id"]], verify_hash=False)
            if info["file"] is None:
                raise DataError("DEPENDENCY_UNAVAILABLE", "历史会话文件关联损坏，无法读取。", 500)
            sessions.append({
                "session_id": row["session_id"],
                "title": row["title"],
                **info,
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "message_count": row["message_count"],
                "last_question": row["last_question"],
            })
        return sessions

    def create_report(self, title: str, items: list[dict]) -> dict:
        report_title = (title or "").strip()
        if not report_title:
            raise DataError("INVALID_ARGUMENT", "报告标题不能为空。", 400)
        if len(report_title) > 200:
            raise DataError("INVALID_ARGUMENT", "报告标题不能超过 200 个字符。", 400)
        if not isinstance(items, list) or not items:
            raise DataError("INVALID_ARGUMENT", "报告至少需要一个分析结果。", 400)
        if len(items) > MAX_REPORT_ITEMS:
            raise DataError(
                "RESOURCE_EXCEEDED", f"报告最多包含 {MAX_REPORT_ITEMS} 个分析结果。", 413,
            )
        try:
            items_json = json.dumps(items, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise DataError("INVALID_ARGUMENT", "报告内容无法保存，请检查结果数据。", 400) from exc
        if len(items_json.encode("utf-8")) > MAX_REPORT_BYTES:
            raise DataError("RESOURCE_EXCEEDED", "报告内容超过大小限制，请减少结果数量或缩小结果范围。", 413)
        report_id = uuid4().hex
        now = _iso(_now())
        try:
            with self._connect() as connection:
                connection.execute(
                    "INSERT INTO reports (report_id, title, item_count, items_json, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (report_id, report_title, len(items), items_json, now, now),
                )
        except sqlite3.Error as exc:
            raise DataError(
                "DEPENDENCY_UNAVAILABLE", "保存报告失败，请检查服务器存储目录。", 503,
            ) from exc
        report = self.get_report(report_id)
        if report is None:
            raise DataError("DEPENDENCY_UNAVAILABLE", "保存报告失败，请稍后重试。", 503)
        return report

    def list_reports(self) -> list[dict]:
        try:
            with self._connect() as connection:
                rows = connection.execute(
                    "SELECT report_id, title, item_count, created_at, updated_at "
                    "FROM reports ORDER BY updated_at DESC, rowid DESC"
                ).fetchall()
        except sqlite3.Error as exc:
            raise DataError(
                "DEPENDENCY_UNAVAILABLE", "读取报告失败，请检查服务器存储目录。", 503,
            ) from exc
        return [
            {
                "report_id": row["report_id"],
                "title": row["title"],
                "item_count": row["item_count"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]

    def get_report(self, report_id: str) -> dict | None:
        try:
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT report_id, title, item_count, items_json, created_at, updated_at "
                    "FROM reports WHERE report_id = ?",
                    (report_id,),
                ).fetchone()
        except sqlite3.Error as exc:
            raise DataError(
                "DEPENDENCY_UNAVAILABLE", "读取报告失败，请检查服务器存储目录。", 503,
            ) from exc
        if row is None:
            return None
        try:
            items = json.loads(row["items_json"])
        except json.JSONDecodeError as exc:
            raise DataError("DEPENDENCY_UNAVAILABLE", "报告数据损坏，无法读取。", 500) from exc
        if not isinstance(items, list):
            raise DataError("DEPENDENCY_UNAVAILABLE", "报告数据损坏，无法读取。", 500)
        return {
            "report_id": row["report_id"],
            "title": row["title"],
            "item_count": row["item_count"],
            "items": items,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def delete_report(self, report_id: str) -> dict | None:
        try:
            with self._connect() as connection:
                row = connection.execute(
                    "SELECT report_id, title FROM reports WHERE report_id = ?",
                    (report_id,),
                ).fetchone()
                if row is None:
                    return None
                connection.execute("DELETE FROM reports WHERE report_id = ?", (report_id,))
        except sqlite3.Error as exc:
            raise DataError(
                "DEPENDENCY_UNAVAILABLE", "删除报告失败，请检查服务器存储目录。", 503,
            ) from exc
        return {"report_id": row["report_id"], "title": row["title"], "deleted": True}

    def _public_file(self, record: dict, status: dict) -> dict:
        position = int(record.get("position", 0))
        return {
            "file_id": record["file_id"],
            "filename": record["filename"],
            "row_count": record["row_count"],
            "columns": record["columns"],
            "suggested_questions": suggested_questions(record["columns"]),
            "warnings": record["warnings"],
            "size_bytes": record["size_bytes"],
            "created_at": record["created_at"],
            "format": record.get("format", "csv"),
            "sheet": record.get("sheet"),
            "sheets": record.get("sheets", []),
            "available": status["available"],
            "message": status["message"],
            "position": position,
            "role": "primary" if position == 0 else "secondary",
        }

    def get_session_file(self, session_id: str) -> dict | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT session_id, title, created_at, updated_at FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                return None
            records = self._session_file_records(connection, session_id)
        return {
            "session_id": row["session_id"],
            "title": row["title"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "file": records[0] if records else None,
            "files": records,
        }

    def get_session(self, session_id: str, *, verify_hash: bool = True) -> dict | None:
        with self._connect() as connection:
            session_row = connection.execute(
                "SELECT session_id, title, created_at, updated_at, current_context_message_id "
                "FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if session_row is None:
                return None
            records = self._session_file_records(connection, session_id)
            message_rows = connection.execute(
                "SELECT * FROM messages WHERE session_id = ? ORDER BY created_at ASC, rowid ASC",
                (session_id,),
            ).fetchall()
        info = self._session_files_public(records, verify_hash=verify_hash)
        if info["file"] is None:
            raise DataError("DEPENDENCY_UNAVAILABLE", "历史会话文件关联损坏，无法读取。", 500)
        context = None
        current_id = session_row["current_context_message_id"]
        if current_id:
            context_row = next((row for row in message_rows if row["message_id"] == current_id), None)
            if context_row is not None:
                context = self._json(context_row["context_json"], None)
        return {
            "session_id": session_row["session_id"],
            "title": session_row["title"],
            "created_at": session_row["created_at"],
            "updated_at": session_row["updated_at"],
            **info,
            "context": context,
            "messages": [self._public_message(row) for row in message_rows],
        }

    @staticmethod
    def _json(value: str | None, default):
        if not value:
            return default
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return default

    def _public_message(self, row: sqlite3.Row) -> dict:
        answers = self._json(row["answers_json"], {})
        result = self._json(row["result_json"], None)
        clarification = None
        if row["clarification_id"] and row["clarification_rule"]:
            clarification = {
                "id": row["clarification_rule"],
                "question": row["clarification_question"] or "",
                "options": self._json(row["clarification_options_json"], {}),
                "clarification_id": row["clarification_id"],
                "expires_at": row["clarification_expires_at"],
            }
        error = None
        if row["error_code"] or row["error_message"]:
            error = {"code": row["error_code"] or "ERROR", "message": row["error_message"] or ""}
        return {
            "message_id": row["message_id"],
            "question": row["question"],
            "status": row["status"],
            "file_id": row["file_id"],
            "clarification": clarification,
            "confirmed": answers if isinstance(answers, dict) else {},
            "result": result,
            "context": self._json(row["context_json"], None),
            "context_used": self._json(row["question_context_json"], None),
            "error": error,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def get_message_by_clarification(self, session_id: str, clarification_id: str) -> dict | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM messages WHERE session_id = ? AND clarification_id = ?",
                (session_id, clarification_id),
            ).fetchone()
        if row is None:
            return None
        return {
            "message_id": row["message_id"],
            "session_id": row["session_id"],
            "question": row["question"],
            "status": row["status"],
            "clarification_id": row["clarification_id"],
            "clarification_rule": row["clarification_rule"],
            "clarification_question": row["clarification_question"],
            "clarification_options": self._json(row["clarification_options_json"], {}),
            "clarification_expires_at": row["clarification_expires_at"],
            "clarification_file_id": row["clarification_file_id"],
            "file_id": row["file_id"],
            "pending_plan": self._json(row["pending_plan_json"], None),
            "answers": self._json(row["answers_json"], {}),
            "context_used": self._json(row["question_context_json"], None),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def add_message(self, session_id: str, question: str) -> str:
        message_id = uuid4().hex
        now = _iso(_now())
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO messages (message_id, session_id, question, status, created_at, updated_at) "
                "VALUES (?, ?, ?, 'pending', ?, ?)",
                (message_id, session_id, question, now, now),
            )
            connection.execute(
                "UPDATE sessions SET updated_at = ? WHERE session_id = ?", (now, session_id),
            )
        return message_id

    def update_message_clarification(
        self,
        message_id: str,
        session_id: str,
        *,
        clarification_id: str,
        rule_id: str,
        question: str,
        options: dict,
        expires_at: str,
        pending_plan: dict,
        answers: dict,
        file_id: str | None = None,
        question_context: dict | None = None,
    ) -> None:
        now = _iso(_now())
        with self._connect() as connection:
            connection.execute(
                "UPDATE messages SET status = 'clarification_required', clarification_id = ?, "
                "clarification_rule = ?, clarification_question = ?, clarification_options_json = ?, "
                "clarification_expires_at = ?, clarification_file_id = ?, "
                "file_id = COALESCE(file_id, ?), pending_plan_json = ?, "
                "question_context_json = COALESCE(?, question_context_json), "
                "answers_json = ?, result_json = NULL, error_code = NULL, error_message = NULL, "
                "updated_at = ? WHERE message_id = ?",
                (
                    clarification_id, rule_id, question, json.dumps(options, ensure_ascii=False),
                    expires_at, file_id, file_id, json.dumps(pending_plan, ensure_ascii=False),
                    json.dumps(question_context, ensure_ascii=False) if question_context is not None else None,
                    json.dumps(answers, ensure_ascii=False), now, message_id,
                ),
            )
            connection.execute(
                "UPDATE sessions SET updated_at = ? WHERE session_id = ?", (now, session_id),
            )

    def set_message_context_used(
        self, message_id: str, session_id: str, *, file_id: str | None,
        question_context: dict,
    ) -> None:
        now = _iso(_now())
        with self._connect() as connection:
            connection.execute(
                "UPDATE messages SET file_id = ?, question_context_json = ?, updated_at = ? "
                "WHERE message_id = ? AND session_id = ?",
                (
                    file_id, json.dumps(question_context, ensure_ascii=False), now,
                    message_id, session_id,
                ),
            )

    def reset_context(self, session_id: str) -> None:
        now = _iso(_now())
        with self._connect() as connection:
            connection.execute(
                "UPDATE sessions SET current_context_message_id = NULL, updated_at = ? "
                "WHERE session_id = ?",
                (now, session_id),
            )

    def get_current_context(self, session_id: str) -> dict | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT m.context_json FROM sessions s JOIN messages m "
                "ON m.message_id = s.current_context_message_id "
                "WHERE s.session_id = ? AND m.session_id = s.session_id AND m.status = 'success'",
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        context = self._json(row["context_json"], None)
        return context if isinstance(context, dict) else None

    def get_message_result(self, session_id: str, message_id: str) -> dict | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT result_json FROM messages WHERE session_id = ? AND message_id = ? "
                "AND status = 'success'",
                (session_id, message_id),
            ).fetchone()
        if row is None:
            return None
        result = self._json(row["result_json"], None)
        return result if isinstance(result, dict) else None

    def list_analysis_contexts(self, session_id: str) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT context_json FROM messages WHERE session_id = ? "
                "AND status = 'success' AND context_json IS NOT NULL "
                "ORDER BY created_at ASC, rowid ASC",
                (session_id,),
            ).fetchall()
        result = []
        for row in rows:
            context = self._json(row["context_json"], None)
            if isinstance(context, dict):
                result.append(context)
        return result

    def update_message_success(
        self, message_id: str, session_id: str, result: dict, answers: dict,
        *, context: dict | None = None, file_id: str | None = None,
    ) -> None:
        now = _iso(_now())
        with self._connect() as connection:
            connection.execute(
                "UPDATE messages SET status = 'success', clarification_id = NULL, "
                "clarification_rule = NULL, clarification_question = NULL, "
                "clarification_options_json = NULL, clarification_expires_at = NULL, "
                "clarification_file_id = NULL, file_id = COALESCE(?, file_id), "
                "pending_plan_json = NULL, answers_json = ?, context_json = ?, result_json = ?, "
                "error_code = NULL, error_message = NULL, updated_at = ? WHERE message_id = ?",
                (
                    file_id, json.dumps(answers, ensure_ascii=False),
                    json.dumps(context, ensure_ascii=False) if context is not None else None,
                    json.dumps(result, ensure_ascii=False), now, message_id,
                ),
            )
            if context is not None:
                connection.execute(
                    "UPDATE sessions SET updated_at = ?, current_context_message_id = ? "
                    "WHERE session_id = ?",
                    (now, message_id, session_id),
                )
            else:
                connection.execute(
                    "UPDATE sessions SET updated_at = ? WHERE session_id = ?", (now, session_id),
                )

    def update_message_error(
        self, message_id: str, session_id: str, code: str, message: str,
        *, answers: dict | None = None,
    ) -> None:
        now = _iso(_now())
        with self._connect() as connection:
            connection.execute(
                "UPDATE messages SET status = 'error', clarification_id = NULL, "
                "clarification_rule = NULL, clarification_question = NULL, "
                "clarification_options_json = NULL, clarification_expires_at = NULL, "
                "clarification_file_id = NULL, pending_plan_json = NULL, result_json = NULL, "
                "error_code = ?, error_message = ?, "
                "updated_at = ?, answers_json = COALESCE(?, answers_json) WHERE message_id = ?",
                (
                    code, message, now,
                    json.dumps(answers, ensure_ascii=False) if answers is not None else None,
                    message_id,
                ),
            )
            connection.execute(
                "UPDATE sessions SET updated_at = ? WHERE session_id = ?", (now, session_id),
            )

    def delete_session(self, session_id: str) -> dict | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT file_id FROM sessions WHERE session_id = ?", (session_id,),
            ).fetchone()
            if row is None:
                return None
            primary_file_id = row["file_id"]
            file_rows = connection.execute(
                "SELECT file_id FROM session_files WHERE session_id = ? ORDER BY position",
                (session_id,),
            ).fetchall()
            file_ids = [item["file_id"] for item in file_rows]
            if primary_file_id not in file_ids:
                file_ids.insert(0, primary_file_id)
            format_rows = connection.execute(
                "SELECT file_id, format FROM files WHERE file_id IN ("
                + ",".join("?" for _ in file_ids) + ")",
                file_ids,
            ).fetchall() if file_ids else []
            formats = {item["file_id"]: item["format"] or "csv" for item in format_rows}
            connection.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            connection.execute("DELETE FROM session_files WHERE session_id = ?", (session_id,))
            connection.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
            files_deleted = []
            for file_id in file_ids:
                if not self._file_is_referenced(connection, file_id):
                    connection.execute("DELETE FROM files WHERE file_id = ?", (file_id,))
                    files_deleted.append(file_id)
        for file_id in files_deleted:
            try:
                self._file_path(file_id, formats.get(file_id, "csv")).unlink(missing_ok=True)
            except (OSError, DataError):
                pass
        return {
            "session_id": session_id,
            "file_id": primary_file_id,
            "file_deleted": primary_file_id in files_deleted,
            "file_ids": file_ids,
            "files_deleted": files_deleted,
        }


def default_data_dir() -> Path:
    override = os.environ.get("DATATALK_DATA_DIR")
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "uploads"


_store: HistoryStore | None = None
_store_lock = Lock()


def get_store() -> HistoryStore:
    global _store
    with _store_lock:
        if _store is None:
            try:
                _store = HistoryStore(default_data_dir())
            except (OSError, sqlite3.Error) as exc:
                raise DataError(
                    "DEPENDENCY_UNAVAILABLE", "初始化历史会话存储失败，请检查服务器存储目录。", 503,
                ) from exc
        return _store


def reset_store() -> None:
    """Tests replace the singleton when switching temporary data directories."""
    global _store
    with _store_lock:
        _store = None
