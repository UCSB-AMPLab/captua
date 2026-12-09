"""
The volume layout migration's files in the data directory: the journal of the
batch in progress (`volume-layout.journal`), the sidecars that could not
follow their masters (`volume-layout.sidecars`), the names of the memo of
volumes whose manifests are missing records, and VolumeLayoutError.

The migration itself is app.core.volume_layout; its plan is in
app.core.volume_layout_plan.

Its tests are in backend/tests/unit (test_volume_layout_*.py and the others that import
app.core.volume_layout); run them with pytest from backend/.

Version: 0.5.0
"""

import json
from pathlib import Path
from typing import List, Optional

from app.core import config


JOURNAL_NAME = "volume-layout.journal"
SIDECARS_NAME = "volume-layout.sidecars"
MISSING_RECORDS_NAME = "volume-layout.missing-records"
JOURNAL_VERSION = 2


class VolumeLayoutError(RuntimeError):
    """The migration cannot proceed safely, for a reason the message gives."""


# ---------------------------------------------------------------------------
# Journal and pending sidecars
# ---------------------------------------------------------------------------

def _journal_file() -> Path:
    return config.settings.data_dir / JOURNAL_NAME


def _sidecars_file() -> Path:
    return config.settings.data_dir / SIDECARS_NAME


def _write_json(path: Path, payload: dict) -> None:
    from capture.utils import atomic_write

    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2)
    atomic_write(path, lambda tmp: Path(tmp).write_text(text, encoding="utf-8"))


def _read_json(path: Path, what: str) -> Optional[dict]:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise VolumeLayoutError(f"The volume layout {what} {path} is unreadable: {e}") from e


def write_layout_journal(payload: dict) -> None:
    """Durably record the moves planned for one volume, before any of them happens."""
    _write_json(_journal_file(), payload)


def read_layout_journal() -> Optional[dict]:
    """The pending journal, or None. An unreadable journal raises VolumeLayoutError.

    It is not discarded: it is the only record of where the files of an
    interrupted batch went.
    """
    return _read_json(_journal_file(), "journal")


def clear_layout_journal() -> None:
    """Remove the journal once its batch has been committed."""
    _journal_file().unlink(missing_ok=True)


def _read_pending_sidecars() -> List[dict]:
    data = _read_json(_sidecars_file(), "sidecar list")
    return list((data or {}).get("entries", []))


def _write_pending_sidecars(entries: List[dict]) -> None:
    if entries:
        _write_json(_sidecars_file(), {"version": 1, "entries": entries})
    else:
        _sidecars_file().unlink(missing_ok=True)
