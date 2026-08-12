import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.db.store import SQLiteStore

_REAL_STORE_DIR = ROOT / "data" / "store"
_REAL_CHROMA_DIR = ROOT / "data" / "chroma"


def _snapshot_files(path: Path) -> set[Path]:
    if not path.exists():
        return set()
    return {candidate for candidate in path.rglob("*") if candidate.is_file()}


@pytest.fixture(scope="session", autouse=True)
def _guard_real_data_dirs_untouched():
    """Fail the suite if any test writes real data/store or data/chroma files.

    Every fixture in this file backs SQLiteStore/Chroma with tmp_path, and
    backend/api/app.py builds its default app lazily, so nothing in the
    suite should ever create files under the real data/store or data/chroma
    directories. This is a regression guard, not the primary mechanism.
    """
    before_store = _snapshot_files(_REAL_STORE_DIR)
    before_chroma = _snapshot_files(_REAL_CHROMA_DIR)
    yield
    new_store = _snapshot_files(_REAL_STORE_DIR) - before_store
    new_chroma = _snapshot_files(_REAL_CHROMA_DIR) - before_chroma
    assert not new_store, (
        f"Tests created unexpected files under {_REAL_STORE_DIR}: {new_store}"
    )
    assert not new_chroma, (
        f"Tests created unexpected files under {_REAL_CHROMA_DIR}: {new_chroma}"
    )


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test.db"


@pytest.fixture
def store(db_path):
    s = SQLiteStore(db_path)
    s.init_schema()
    return s


@pytest.fixture
def chroma_dir(tmp_path):
    d = tmp_path / "chroma"
    d.mkdir()
    return d
