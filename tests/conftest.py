import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ["EMBEDDER"] = "hash"
os.environ.pop("LLM_API_KEY", None)
os.environ.pop("OPENROUTER_API_KEY", None)

from concord.config import Settings  # noqa: E402
from concord.core import Platform  # noqa: E402


@pytest.fixture
def make(tmp_path):
    made = []

    def _make(data_dir=None, **kw):
        coder_op = kw.pop("coder_op", ">=")
        p = Platform(
            Settings(data_dir=data_dir or tmp_path / "data", index_dir=tmp_path / "no-index", **kw),
            coder_op=coder_op,
        )
        made.append(p)
        return p

    yield _make
    for p in made:
        try:
            p.close()
        except Exception:
            pass
