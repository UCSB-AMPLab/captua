"""The file helpers the plan for adopting captures shares (NEH-387).

The plan (app.core.adopt_captures) and its colour card shots
(app.core.adopt_shots) read the source's files through these: a file's
size, whether a stored path is a file inside the storage, a directory's
listing read once with its files by casefolded name (_Listings), the swap
of a name's stem prefix, whether a file is outside its own folder, and a
path resolved for comparison.

Its tests are in backend/tests/unit (test_adopt_captures_plan.py,
test_adopt_plan_branches.py); run them with pytest from backend/.

Version: 0.5.0
"""
import os
from pathlib import Path
from typing import Optional


def _size(path: Optional[Path]) -> int:
    try:
        return path.stat().st_size if path is not None else 0
    except OSError:
        return 0


def _on_disk(path) -> bool:
    from app.core.paths import resolve_within_storage

    resolved = resolve_within_storage(str(path)) if path is not None else None
    return resolved is not None and resolved.is_file()


def _list_dir(directory: Path) -> list:
    """The entries of `directory`, as paths under it; none for a directory that cannot be listed."""
    try:
        with os.scandir(directory) as entries:
            return [Path(e.path) for e in entries]
    except OSError:
        return []


class _Listings:
    """Each directory's listing, read once, with its files by casefolded name."""

    def __init__(self):
        self._by_dir = {}

    def find(self, path: Path) -> Optional[Path]:
        """The listed file whose name is `path`'s name, compared case-insensitively, or None."""
        directory = path.parent
        if directory not in self._by_dir:
            self._by_dir[directory] = {p.name.casefold(): p for p in _list_dir(directory) if p.is_file()}
        return self._by_dir[directory].get(path.name.casefold())


def _swap_prefix(name: str, old: str, new: str) -> str:
    """`name` with its first len(old) characters, `old` in any case, replaced by `new`."""
    return new + name[len(old):]


def _outside_folder(path: Path, folder: Path) -> bool:
    try:
        return path.resolve().parent != folder.resolve()
    except (OSError, ValueError):
        return True


def _resolved(path: Path) -> str:
    try:
        return str(path.resolve())
    except (OSError, ValueError):
        return str(path)
