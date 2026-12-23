from pathlib import Path
import sqlite3

import pytest

from datatalk.errors import DataError
from datatalk.history import HistoryStore
from datatalk.ingestion import parse_csv

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = (ROOT / "data/sample_sales.csv").read_bytes()
TIME = (ROOT / "data/sample_time.csv").read_bytes()


def _store_with_session(tmp_path):
    store = HistoryStore(tmp_path)
    data = parse_csv("sample_sales.csv", SAMPLE)
    store.save_upload("file-1", data.metadata("file-1"), SAMPLE)
    session = store.create_session("file-1", "销售会话")
    return store, session["session_id"]


def test_store_persists_file_session_and_message_across_reopen(tmp_path):
    store, session_id = _store_with_session(tmp_path)
    message_id = store.add_message(session_id, "已完成订单的订单金额合计是多少？")
    result = {
        "status": "success",
        "columns": ["商品类别", "value"],
        "rows": [["食品", 650]],
        "sql": "SELECT 1",
        "source": "sample_sales.csv",
        "message": "",
        "message_id": message_id,
        "session_id": session_id,
    }
    store.update_message_success(message_id, session_id, result, {})

    reopened = HistoryStore(tmp_path)
    sessions = reopened.list_sessions()
    assert len(sessions) == 1
    assert sessions[0]["session_id"] == session_id
    assert sessions[0]["message_count"] == 1
    assert sessions[0]["file"]["available"] is True
    detail = reopened.get_session(session_id)
    assert detail["messages"][0]["status"] == "success"
    assert detail["messages"][0]["result"]["rows"] == [["食品", 650]]
    assert (tmp_path / "files" / "file-1.csv").read_bytes() == SAMPLE


def test_missing_csv_is_reported_but_history_stays_readable(tmp_path):
    store, session_id = _store_with_session(tmp_path)
    store.add_message(session_id, "问题")
    (tmp_path / "files" / "file-1.csv").unlink()

    detail = store.get_session(session_id)
    assert detail["file"]["available"] is False
    assert "缺失" in detail["file"]["message"]
    assert len(detail["messages"]) == 1
    with pytest.raises(DataError) as err:
        store.read_file("file-1")
    assert err.value.http_status == 404
    assert "缺失" in err.value.message


def test_changed_csv_is_detected_by_hash(tmp_path):
    store, session_id = _store_with_session(tmp_path)
    path = tmp_path / "files" / "file-1.csv"
    content = bytearray(path.read_bytes())
    index = content.find(b"160")
    assert index >= 0
    content[index:index + 3] = b"161"
    path.write_bytes(content)

    detail = store.get_session(session_id)
    assert detail["file"]["available"] is False
    assert "变化或损坏" in detail["file"]["message"]
    with pytest.raises(DataError) as err:
        store.read_file("file-1")
    assert err.value.http_status == 409
    assert "变化或损坏" in err.value.message


def test_reopen_marks_interrupted_pending_message_as_error(tmp_path):
    store, session_id = _store_with_session(tmp_path)
    store.add_message(session_id, "尚未完成的提问")

    reopened = HistoryStore(tmp_path)
    detail = reopened.get_session(session_id)
    message = detail["messages"][0]
    assert message["status"] == "error"
    assert message["error"]["code"] == "DEPENDENCY_UNAVAILABLE"
    assert "未完成" in message["error"]["message"]


def test_delete_session_keeps_shared_csv_until_last_session(tmp_path):
    store = HistoryStore(tmp_path)
    data = parse_csv("sample_sales.csv", SAMPLE)
    store.save_upload("file-1", data.metadata("file-1"), SAMPLE)
    first = store.create_session("file-1", "A")
    second = store.create_session("file-1", "B")
    path = tmp_path / "files" / "file-1.csv"

    removed = store.delete_session(first["session_id"])
    assert removed["file_deleted"] is False
    assert path.exists()
    removed = store.delete_session(second["session_id"])
    assert removed["file_deleted"] is True
    assert not path.exists()
    assert store.list_sessions() == []
    assert store.get_file("file-1") is None


def test_legacy_session_without_session_files_row_is_migrated(tmp_path):
    store, session_id = _store_with_session(tmp_path)
    with sqlite3.connect(tmp_path / "history.sqlite3") as connection:
        connection.execute("DROP TABLE session_files")

    reopened = HistoryStore(tmp_path)
    detail = reopened.get_session(session_id)
    assert len(detail["files"]) == 1
    assert detail["files"][0]["file_id"] == "file-1"
    assert detail["files"][0]["position"] == 0
    assert detail["files"][0]["role"] == "primary"
    assert detail["file"]["file_id"] == "file-1"
    assert detail["files_available"] is True
    listing = reopened.list_sessions()
    assert listing[0]["files"][0]["file_id"] == "file-1"
    with sqlite3.connect(tmp_path / "history.sqlite3") as connection:
        count = connection.execute("SELECT COUNT(*) FROM session_files").fetchone()[0]
    assert count == 1


def test_legacy_database_without_context_columns_is_migrated(tmp_path):
    store, session_id = _store_with_session(tmp_path)
    message_id = store.add_message(session_id, "已完成订单的订单金额合计是多少？")
    store.update_message_success(message_id, session_id, {
        "status": "success", "columns": ["value"], "rows": [[10]],
        "sql": "SELECT 1", "source": "sample_sales.csv", "message": "",
    }, {})
    with sqlite3.connect(tmp_path / "history.sqlite3") as connection:
        connection.execute("ALTER TABLE sessions DROP COLUMN current_context_message_id")
        for name in ("file_id", "context_json", "question_context_json"):
            connection.execute(f"ALTER TABLE messages DROP COLUMN {name}")

    reopened = HistoryStore(tmp_path)
    detail = reopened.get_session(session_id)
    assert detail["context"] is None
    message = detail["messages"][0]
    assert message["status"] == "success"
    assert message["file_id"] is None
    assert message["context"] is None
    assert message["context_used"] is None
    assert reopened.get_current_context(session_id) is None


def test_store_supports_two_files_and_detach_second(tmp_path):
    store, session_id = _store_with_session(tmp_path)
    time_data = parse_csv("sample_time.csv", TIME)
    store.save_upload("file-2", time_data.metadata("file-2"), TIME)

    attached = store.attach_file(session_id, "file-2")
    assert [item["file_id"] for item in attached["files"]] == ["file-1", "file-2"]
    assert [item["position"] for item in attached["files"]] == [0, 1]
    assert [item["role"] for item in attached["files"]] == ["primary", "secondary"]
    assert attached["files_available"] is True

    reopened = HistoryStore(tmp_path)
    detail = reopened.get_session(session_id)
    assert [item["file_id"] for item in detail["files"]] == ["file-1", "file-2"]
    assert (tmp_path / "files" / "file-1.csv").exists()
    assert (tmp_path / "files" / "file-2.csv").exists()

    detached = reopened.detach_file(session_id, "file-2")
    assert [item["file_id"] for item in detached["files"]] == ["file-1"]
    assert detached["removed_file_id"] == "file-2"
    assert detached["file_deleted"] is True
    assert not (tmp_path / "files" / "file-2.csv").exists()
    assert reopened.get_file("file-2") is None


def test_attach_limits_and_primary_protection(tmp_path):
    store, session_id = _store_with_session(tmp_path)
    time_data = parse_csv("sample_time.csv", TIME)
    store.save_upload("file-2", time_data.metadata("file-2"), TIME)
    sales_data = parse_csv("sample_sales.csv", SAMPLE)
    store.save_upload("file-3", sales_data.metadata("file-3"), SAMPLE)
    store.attach_file(session_id, "file-2")
    attached = store.attach_file(session_id, "file-3")
    assert [item["file_id"] for item in attached["files"]] == ["file-1", "file-2", "file-3"]

    with pytest.raises(DataError) as err:
        store.attach_file(session_id, "file-2")
    assert err.value.http_status == 409
    assert "已关联" in err.value.message

    with pytest.raises(DataError) as err:
        store.attach_file("missing-session", "file-3")
    assert err.value.http_status == 404

    with pytest.raises(DataError) as err:
        store.detach_file(session_id, "file-1")
    assert err.value.http_status == 409
    assert "第一份数据表" in err.value.message

    with pytest.raises(DataError) as err:
        store.detach_file(session_id, "missing-file")
    assert err.value.http_status == 404


def test_delete_two_file_session_keeps_shared_second_file(tmp_path):
    store = HistoryStore(tmp_path)
    sales = parse_csv("sample_sales.csv", SAMPLE)
    time_data = parse_csv("sample_time.csv", TIME)
    store.save_upload("file-1", sales.metadata("file-1"), SAMPLE)
    store.save_upload("file-2", time_data.metadata("file-2"), TIME)
    first = store.create_session("file-1", "A")
    store.attach_file(first["session_id"], "file-2")
    second = store.create_session("file-2", "B")

    removed = store.delete_session(first["session_id"])
    assert removed["file_id"] == "file-1"
    assert removed["file_deleted"] is True
    assert removed["file_ids"] == ["file-1", "file-2"]
    assert removed["files_deleted"] == ["file-1"]
    assert not (tmp_path / "files" / "file-1.csv").exists()
    assert (tmp_path / "files" / "file-2.csv").exists()
    assert store.get_session(second["session_id"])["files"][0]["file_id"] == "file-2"

    removed = store.delete_session(second["session_id"])
    assert removed["file_deleted"] is True
    assert not (tmp_path / "files" / "file-2.csv").exists()
