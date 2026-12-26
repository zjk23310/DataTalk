import atexit
import os
from pathlib import Path
import shutil
import tempfile

import pytest

from datatalk import history

_BASE_DIR = Path(tempfile.mkdtemp(prefix="datatalk-test-history-"))
atexit.register(shutil.rmtree, _BASE_DIR, ignore_errors=True)
os.environ["DATATALK_DATA_DIR"] = str(_BASE_DIR)


@pytest.fixture(autouse=True)
def isolate_history_store(tmp_path, monkeypatch):
    monkeypatch.setenv("DATATALK_DATA_DIR", str(tmp_path))
    history.reset_store()
    yield
    history.reset_store()
