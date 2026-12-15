"""No source module of the backend is longer than 1,000 lines (NEH-299).

A module that reaches the limit is split into sibling modules by concern
before more is added to it. The limit covers every Python file under
`app/` and `capture/`. Tests and the Alembic migrations are outside it:
a test file follows the module it covers, and a migration is never
edited after it has run on a unit.

No database, no camera and no network: the test reads the source files.

    python -m pytest tests/unit/test_source_file_length.py

Version: 0.5.0
"""

from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
SOURCE_DIRS = ("app", "capture")
LIMIT = 1000


def _line_count(path: Path) -> int:
    with path.open("rb") as handle:
        return sum(1 for _ in handle)


def test_no_source_module_is_longer_than_the_limit():
    files = [path for name in SOURCE_DIRS for path in sorted((BACKEND / name).rglob("*.py"))]
    assert files, "no source files found under app/ and capture/"
    too_long = {
        str(path.relative_to(BACKEND)): lines
        for path in files
        if (lines := _line_count(path)) > LIMIT
    }
    assert too_long == {}
