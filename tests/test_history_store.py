from pathlib import Path

import pytest

from datatalk.errors import DataError
from datatalk.history import HistoryStore
from datatalk.ingestion import parse_csv

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = (ROOT / "data/sample_sales.csv").read_bytes()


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
