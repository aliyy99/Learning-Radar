import os
import sys
import tempfile
from pathlib import Path

# Tests must not touch the real database: set a temporary DB BEFORE the app is imported.
_TMP_DB = Path(tempfile.mkdtemp()) / "test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_DB.as_posix()}"
os.environ["LLM_PROVIDER"] = "none"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _clear_llm_cache():
    from app.services.ai_service import clear_cache

    clear_cache()
    yield
    clear_cache()
