"""
This module deals with the files a digitisation list import keeps under
`<DATA_DIR>/imports/<list-id>/`: the uploaded file as `list.json`
(store_list_file), the numbered report of each run (store_report,
latest_report), the done marks (read_done_marks, set_done_mark), the
digitisation queue's own list (store_queue_list), the per-list lock
(_list_lock), and every stored list read back for the queue (stored_lists).

The import itself is app.core.list_import, and the checks of a list file are
app.core.list_import_checks. Its log lines carry the logger name
app.core.list_import.

Its tests are in backend/tests/unit (test_list_import.py,
test_list_import_hash_order.py, test_import_queue.py,
test_list_import_lone_surrogates.py); run them with pytest from backend/.

Version: 0.5.0
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import re
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

# The module, not the settings object, so that a reloaded config is seen.
from app.core import config
from app.core.list_import_checks import ListRefused, ListUnreadable, check_envelope, parse_list_file

logger = logging.getLogger("app.core.list_import")


# A temporary file older than this was left by a run that crashed between
# writing it and renaming or linking it; no run holds the lock that long.
STALE_TEMP_SECONDS = 3600


def _remove_stale_temporaries(directory: Path) -> None:
    """Remove `.tmp-*` files in one list's directory last modified over an hour ago."""
    cutoff = time.time() - STALE_TEMP_SECONDS
    for path in directory.glob(".tmp-*"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            logger.warning("Could not remove the stale temporary file %s", path)


class _list_lock:
    """An exclusive flock on `<reports_dir>/<list-id>/.lock`, or nothing if it cannot be made.

    On entry, after the lock is taken (or found unavailable), stale
    temporary files in the list's directory are removed.
    """

    def __init__(self, list_id: str):
        self.path = reports_dir() / list_id / ".lock"
        self.fd = None

    @property
    def held(self) -> bool:
        """Whether this run holds the lock (False when it could not be made)."""
        return self.fd is not None

    def __enter__(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
            fcntl.flock(self.fd, fcntl.LOCK_EX)
        except OSError:
            logger.exception("Could not lock %s; importing without the lock", self.path)
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None
        _remove_stale_temporaries(self.path.parent)
        return self

    def __exit__(self, *exc):
        if self.fd is not None:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_UN)
            finally:
                os.close(self.fd)
        return False


def _run_files(directory: Path, list_id: str) -> list[tuple[int, Path]]:
    """(run number, path) for each stored run of a list, in run order."""
    runs = []
    for path in directory.glob(f"import-report_{list_id}_run*.json"):
        match = _RUN_RE.fullmatch(path.name[len(f"import-report_{list_id}_"):])
        if match:
            runs.append((int(match.group(1)), path))
    return sorted(runs)


_RUN_RE = re.compile(r"run(\d+)\.json")


def _write_new_file(target: Path, data: bytes, suffix: str) -> None:
    """Create `target` holding `data`, or raise FileExistsError if it exists.

    The data goes to a temporary file in the same directory, which is
    hard-linked to the name (failing if the name exists), so a reader never
    sees half a file. Without hard links the name is created with
    O_CREAT|O_EXCL and written in place, and removed if the write fails.
    """
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".tmp-", suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(tmp, target)
            return
        except FileExistsError:
            raise
        except OSError:
            pass  # no hard links on this filesystem
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        try:
            os.unlink(target)
        except OSError:
            pass
        raise


LIST_FILE_NAME = "list.json"


def store_list_file(list_id: str, raw: bytes) -> Path:
    """Keep the uploaded list, byte for byte, as `<reports_dir>/<list-id>/list.json`.

    Written exclusively and atomically, as the hash file is
    (_write_new_file). A list id is imported again only from a file with
    the same SHA-256 (_check_hash), so an existing copy that holds these
    bytes is kept as it is. One that does not (damaged, or unreadable) is
    replaced atomically: a temporary file, fsynced, then os.replace. Raises
    OSError if the file cannot be written or replaced.
    """
    directory = reports_dir() / str(uuid.UUID(list_id))
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / LIST_FILE_NAME
    try:
        _write_new_file(target, raw, ".json")
        return target
    except FileExistsError:
        pass
    try:
        if target.read_bytes() == raw:
            return target
    except OSError:
        logger.warning("Could not read the kept file of list %s; replacing it", list_id)
    _replace_file(target, raw)
    return target


def _list_items(document: Any, list_id: str) -> Optional[list[dict]]:
    """The items of a stored list file, in list order; None if it is not this list's file.

    List order is `sequence`, then position in the file; an item without
    an integer sequence comes after those with one. An item that is not a
    JSON object has no fields to show and is left out. `notes` is given as
    the file has it when it is a string, and so is `action`, which the
    contract does not name; any other value of either is None. `assignee`
    (contract 1.7, a queue entry's unit username) is a string or None, and
    `withdrawn` is True only when the item says true; a file import's items
    have neither, so None and False. `itemId` is the queue entry's id, or
    None, and `retakes` the entry's list of retakes as the item gives it
    (a spot recapture's), or [] when it has none.
    """
    try:
        found_id, _, items = check_envelope(document)
    except ListRefused:
        return None
    if found_id != list_id:
        return None

    def text(item: dict, key: str) -> Optional[str]:
        value = item.get(key)
        return value if isinstance(value, str) else None

    out = []
    for position, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        sequence = item.get("sequence")
        if isinstance(sequence, bool) or not isinstance(sequence, int):
            sequence = None
        out.append({
            "position": position,
            "sequence": sequence,
            "referenceCode": text(item, "referenceCode"),
            "filenameStem": text(item, "filenameStem"),
            "title": text(item, "title"),
            "notes": text(item, "notes"),
            "action": text(item, "action"),
            "assignee": text(item, "assignee"),
            "withdrawn": item.get("withdrawn") is True,
            "itemId": text(item, "itemId"),
            "retakes": item["retakes"] if isinstance(item.get("retakes"), list) else [],
        })
    out.sort(key=lambda i: (i["sequence"] is None, i["sequence"] or 0, i["position"]))
    return out


def stored_lists() -> list[dict]:
    """Every list imported on this unit, newest import first, with its items from its list.json.

    A list is a directory under reports_dir() named by a UUID and holding
    a report latest_report can read, a list.json readable as that list, or
    both. `listName`, `projectId` and `importedAt` come from the latest
    report; without one (its import could not store it), `listName` comes
    from the file, the other two are None, and the list comes after every
    dated one. `items` is in list order (_list_items); when list.json is
    missing, cannot be read as a list, or is another list's file, `items`
    is empty and `listFileMissing` is True. `source` is `queue` for the
    digitisation queue synced with Fisqua (its report says so), else
    `file`. Reads only.
    """
    root = reports_dir()
    try:
        directories = [p for p in root.iterdir() if p.is_dir()]
    except OSError:
        return []
    lists = [entry for entry in map(_stored_list, directories) if entry is not None]
    dated = sorted((e for e in lists if e["importedAt"] is not None),
                   key=lambda e: (str(e["importedAt"]), e["listId"]), reverse=True)
    undated = sorted((e for e in lists if e["importedAt"] is None), key=lambda e: e["listId"])
    return dated + undated


def _stored_list(directory: Path) -> Optional[dict]:
    """stored_lists' entry for one directory under reports_dir(), or None when it holds no list.

    A list's directory is named by its id in canonical UUID form, and holds
    a report latest_report can read, a list.json readable as that list, or
    both.
    """
    try:
        list_id = str(uuid.UUID(directory.name))
    except ValueError:
        return None
    if list_id != directory.name:
        return None
    items, file_name = _stored_items(directory, list_id)
    found = latest_report(list_id)
    if found is not None:
        report = json.loads(found[1].decode("utf-8"))
    elif items is not None:
        report = {"listName": file_name}
    else:
        return None
    return {
        "listId": list_id,
        "source": QUEUE_SOURCE if report.get("source") == QUEUE_SOURCE else "file",
        "listName": report.get("listName"),
        "projectId": report.get("projectId"),
        "importedAt": report.get("importedAt"),
        "listFileMissing": items is None,
        "doneMarks": read_done_marks(list_id) if items else {},
        "items": items or [],
    }


def _stored_items(directory: Path, list_id: str) -> tuple[Optional[list[dict]], Optional[str]]:
    """The items of the list.json in `directory` (_list_items) and its list name; (None, None) when it is not this list's."""
    try:
        document = parse_list_file((directory / LIST_FILE_NAME).read_bytes())
        items = _list_items(document, list_id)
        if items is not None:
            return items, document["list"]["name"]
    except (OSError, ListUnreadable):
        pass
    return None, None


DONE_FILE_NAME = "done.json"

# The `source` of the digitisation queue's reports and of its entry in stored_lists.
QUEUE_SOURCE = "queue"
# The list id the digitisation queue is stored under, the same on every unit.
QUEUE_LIST_ID = str(uuid.uuid5(uuid.NAMESPACE_OID, "captua.fisqua-digitisation-queue"))
# How many of the queue's report runs are kept, newest first.
QUEUE_REPORTS_KEPT = 20


def store_queue_list(list_id: str, document: dict, report: dict) -> None:
    """Keep one applied queue revision as the list `list_id`: its list.json, then a report run.

    `document` is a digitisation-list envelope whose id is `list_id`; it
    replaces list.json whole and atomically, since each revision is the
    whole queue. `report` is stored as the list's next run (store_report),
    with `source` set to QUEUE_SOURCE, so stored_lists dates the list by
    the revision's `importedAt`. No hash file is written: a revision is
    never refused as ListIdReused, and a file upload under this id is
    refused as ListUnverifiable, since its runs carry no fileSha256. Under
    the list lock, which done marks also take. Raises OSError if either
    write fails.
    """
    list_id = str(uuid.UUID(list_id))
    directory = reports_dir() / list_id
    directory.mkdir(parents=True, exist_ok=True)
    with _list_lock(list_id):
        _replace_file(directory / LIST_FILE_NAME,
                      json.dumps(document, ensure_ascii=False, indent=2).encode("utf-8"))
        store_report({**report, "listId": list_id, "source": QUEUE_SOURCE})
        _prune_runs(directory, list_id, QUEUE_REPORTS_KEPT)


def _prune_runs(directory: Path, list_id: str, keep: int) -> None:
    """Remove all but the `keep` highest-numbered report runs of a list; a failure is logged.

    For the digitisation queue only, which stores a run per applied
    revision: a file import's runs are its import history and are kept.
    """
    runs = _run_files(directory, list_id)
    for _, path in runs[:-keep] if keep > 0 else runs:
        try:
            path.unlink()
        except OSError:
            logger.warning("Could not remove the old queue report %s", path)


class ListItemNotFound(Exception):
    """No stored list file of this id holds an item at this position."""


def done_key(list_id: str, item: dict) -> Any:
    """What an item's done mark is keyed by: its itemId in the digitisation queue, else its position.

    Queue positions change from one revision to the next; an entry's itemId
    does not. None for a queue item without an itemId, which cannot be marked.
    """
    if str(uuid.UUID(list_id)) == QUEUE_LIST_ID:
        return item.get("itemId")
    return item["position"]


def read_done_marks(list_id: str) -> dict:
    """The items marked done by hand, as key -> {by, at}, from `<list-id>/done.json`.

    The key is done_key's: the position, an int, for a file's list, held in
    the file as {"<position>": {"done": true, "by": ..., "at": ...}}; the
    itemId for the digitisation queue, {"<itemId>": {...}}. A file that is
    missing, unreadable or not such an object reads as no marks, and an
    entry that is not one is skipped, so a damaged file never stops the
    queue from being read.
    """
    path = reports_dir() / str(uuid.UUID(list_id)) / DONE_FILE_NAME
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    if not isinstance(data, dict):
        return {}
    by_item = str(uuid.UUID(list_id)) == QUEUE_LIST_ID
    marks = {}
    for key, entry in data.items():
        if not (isinstance(key, str) and key and isinstance(entry, dict) and entry.get("done") is True):
            continue
        if by_item:
            marks[key] = {"by": entry.get("by"), "at": entry.get("at")}
        elif key.isdigit():
            marks[int(key)] = {"by": entry.get("by"), "at": entry.get("at")}
    return marks


class ListItemIdDiffers(Exception):
    """The item at the position is not the queue entry the caller named."""


class ListItemIdRequired(Exception):
    """A done mark on the digitisation queue named no itemId; nothing has been written."""


def set_done_mark(list_id: str, position: int, done: bool, actor: Optional[str],
                  item_id: Optional[str] = None) -> tuple[dict, Optional[dict]]:
    """Mark the item at `position` done (or remove its mark), under the list lock.

    Returns the item, as _list_items gives it, and its mark ({by, at}, or
    None once removed). Raises ListItemNotFound when the list has no stored
    file readable as that list, the file holds no item object at that
    position, or (in the digitisation queue) that item has no itemId. The
    mark is keyed by done_key: a queue item's by its itemId, so it stays
    with the entry when a later revision moves it. For the queue `item_id`
    is required (ListItemIdRequired without it), and an item at that
    position whose itemId differs raises ListItemIdDiffers, so a mark sent
    against an older revision is not put on another entry.
    done.json is rewritten whole, atomically (a temporary file,
    fsynced, then os.replace); a damaged one is read as no marks and so
    replaced. Raises OSError, with done.json unchanged, if it cannot be
    written.
    """
    list_id = str(uuid.UUID(list_id))
    if list_id == QUEUE_LIST_ID and item_id is None:
        # A position alone names whatever entry the latest revision put
        # there, which may not be the one the caller saw.
        raise ListItemIdRequired(list_id)
    directory = reports_dir() / list_id
    if not directory.is_dir():
        raise ListItemNotFound(list_id)
    with _list_lock(list_id) as lock:
        # Unlike the import, which creates its files exclusively, this is a
        # read and a rewrite: without the lock two marks could each read the
        # old file and the later write would drop the earlier mark.
        if not lock.held:
            raise OSError(f"could not lock list {list_id}")
        try:
            items = _list_items(parse_list_file((directory / LIST_FILE_NAME).read_bytes()), list_id)
        except (OSError, ListUnreadable):
            items = None
        item = next((i for i in items or [] if i["position"] == position), None)
        if item is None:
            raise ListItemNotFound(list_id)
        if item_id is not None and item.get("itemId") != item_id:
            raise ListItemIdDiffers(list_id)
        key = done_key(list_id, item)
        if key is None:
            raise ListItemNotFound(list_id)
        marks = read_done_marks(list_id)
        if done:
            marks[key] = {
                "by": actor,
                "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            }
        else:
            marks.pop(key, None)
        body = {str(k): {"done": True, **mark} for k, mark in sorted(marks.items())}
        _replace_file(directory / DONE_FILE_NAME, json.dumps(body, ensure_ascii=False, indent=2).encode("utf-8"))
    return item, marks.get(key)


def _replace_file(target: Path, data: bytes) -> None:
    """Write `target` atomically: a temporary file beside it, fsynced, then os.replace. Raises OSError."""
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".tmp-", suffix=target.suffix)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _next_run_number(directory: Path, list_id: str) -> int:
    runs = _run_files(directory, list_id)
    return runs[-1][0] + 1 if runs else 1


def reports_dir() -> Path:
    """Where import reports are kept: `<DATA_DIR>/imports`."""
    return config.settings.data_dir / "imports"


def report_filename(list_id: str) -> str:
    """The contract's name for the report, `import-report_<list-id>.json`."""
    return f"import-report_{list_id}.json"


def store_report(report: dict) -> Path:
    """Write the report as `<reports_dir>/<list-id>/import-report_<list-id>_run<NNNN>.json`.

    One file per run, numbered from 1, so a re-import's report does not
    replace the first one's, and the order does not depend on the clock.
    No run is ever overwritten: a taken number moves the write on to the
    next one. `reportStored` is not written. Raises OSError if the report
    cannot be written.

    The report is written to a temporary file and hard-linked to the run's
    name, which fails if that name exists, so a reader never sees half a
    report. On a filesystem without hard links (FAT or exFAT, which an
    external drive may use) the run's name is created with O_CREAT|O_EXCL
    and written in place instead; a failed write removes it.
    """
    list_id = str(uuid.UUID(report["listId"]))  # never a path component from the file unchecked
    directory = reports_dir() / list_id
    directory.mkdir(parents=True, exist_ok=True)
    body = {k: v for k, v in report.items() if k != "reportStored"}
    try:
        data = json.dumps(body, ensure_ascii=False, indent=2).encode("utf-8")
    except UnicodeEncodeError:
        # A string UTF-8 cannot hold (a lone surrogate, which the parser
        # refuses before an import starts): written with \\u escapes
        # instead, so the report is still stored.
        data = json.dumps(body, ensure_ascii=True, indent=2).encode("ascii")
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        number = _next_run_number(directory, list_id)
        while True:
            target = _run_path(directory, list_id, number)
            try:
                os.link(tmp, target)
                return target
            except FileExistsError:
                number += 1
            except OSError:
                break  # no hard links on this filesystem
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    return _create_run_exclusively(directory, list_id, number, data)


def _run_path(directory: Path, list_id: str, number: int) -> Path:
    return directory / f"import-report_{list_id}_run{number:04d}.json"


def _create_run_exclusively(directory: Path, list_id: str, number: int, data: bytes) -> Path:
    """Create the first free run name from `number` with O_EXCL, and write the report into it."""
    while True:
        target = _run_path(directory, list_id, number)
        try:
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            break
        except FileExistsError:
            number += 1
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        try:
            os.unlink(target)
        except OSError:
            pass
        raise
    return target


def latest_report(list_id: str) -> Optional[tuple[Path, bytes]]:
    """The highest-numbered run of a list that parses as its report, as (path, bytes), or None.

    A run parses as the report when it is UTF-8 JSON holding an object
    whose listId is this list's. A run that does not (one half written by
    the no-hard-link fallback, damaged, or unreadable) is skipped and
    logged, and the next lower run is tried. `list_id` must be a UUID.
    The bytes returned are the ones that were parsed, so the caller serves
    exactly what was checked.
    """
    list_id = str(uuid.UUID(list_id))
    for _, path in reversed(_run_files(reports_dir() / list_id, list_id)):
        try:
            data = path.read_bytes()
            body = json.loads(data.decode("utf-8"))
        except (OSError, ValueError, RecursionError) as exc:
            logger.warning("Skipping the import report %s, which cannot be read: %s", path.name, exc)
            continue
        if not isinstance(body, dict) or body.get("listId") != list_id:
            logger.warning("Skipping the import report %s, which is not this list's report", path.name)
            continue
        return path, data
    return None


def latest_report_path(list_id: str) -> Optional[Path]:
    """The path latest_report would serve, or None. `list_id` must be a UUID."""
    found = latest_report(list_id)
    return found[0] if found else None
