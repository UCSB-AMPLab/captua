"""USB copies: the less travelled failures of one file's copy, of the job and of its start.

test_testing_space_usb.py and test_quick_scan_usb.py copy volumes and quick
scans along their usual paths and their common failures. This file pins
the rest, one branch each: a source that is not a regular file once
opened; an fsync, a close or a rename of the written file that fails, with
the `.part` removed; a removal of the `.part` that fails in turn; a
mountpoint already there; free space that cannot be read; a copy that
wrote nothing; a verifying source with a file not read back; anything
else the copy raises; folders that cannot be synced; a removal or an end
entry that fails after the copy; a file the stored names point to that
cannot be looked at; and a start for a volume that is not there.

    python -m pytest tests/unit/test_usb_copy_branches.py

Version: 0.5.0
"""

import errno
import logging
import os
from types import SimpleNamespace

import pytest

from tests.unit.test_testing_space_capture import (  # noqa: F401  (backend, lookups and unit are fixtures)
    backend, lookups, unit,
)
from tests.unit.test_testing_space_usb import (  # noqa: F401  (drives is a fixture)
    _failed, _mounted_and_unmounted, _on_drive, _run, _volume, drives,
)


class _Os:
    """The os module, with the calls a test names replaced; os.path and the rest as they are."""

    def __init__(self, **replaced):
        self._replaced = replaced

    def __getattr__(self, name):
        return self._replaced.get(name, getattr(os, name))


def _job(tmp_path, opener=None):
    from app.core import usb_copy

    source = SimpleNamespace(open=opener or (lambda src: os.open(src, os.O_RDONLY)))
    return usb_copy.UsbCopyJob(1, "stem", {"name": "sda1"}, str(tmp_path / "mnt"), "folder", "a", source=source)


def _copy(job, src, dest, expected=None):
    from app.core import usb_copy

    return usb_copy._copy_one(job, src, dest, expected)


def _failure(fn, *args):
    from app.core import usb_copy

    with pytest.raises(usb_copy._Failed) as caught:
        fn(*args)
    return caught.value.code


@pytest.fixture
def files(tmp_path):
    src = tmp_path / "src.bin"
    src.write_bytes(b"0123456789" * 10)
    out = tmp_path / "out"
    out.mkdir()
    return SimpleNamespace(src=str(src), dest=str(out / "dest.bin"), part=str(out / "dest.bin.part"), out=out)


# ---------------------------------------------------------------------------
# One file's copy (_copy_one)
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_source_that_is_not_a_regular_file_once_opened_is_counted_and_nothing_written(tmp_path, files):
    job = _job(tmp_path)
    assert _copy(job, str(tmp_path), files.dest) is None
    assert job.skipped["not_regular"] == 1 and job.done == 0
    assert list(files.out.iterdir()) == []


@pytest.mark.unit
def test_a_copy_writes_through_a_part_and_counts_it(tmp_path, files):
    job = _job(tmp_path)
    _copy(job, files.src, files.dest)
    assert open(files.dest, "rb").read() == b"0123456789" * 10
    assert not os.path.lexists(files.part)
    assert (job.done, job.bytes_done, job.verified) == (1, 100, 0)


@pytest.mark.unit
@pytest.mark.parametrize("code,expected", [(errno.ENOSPC, "usb_full"), (errno.EIO, "usb_write")])
def test_an_fsync_that_fails_removes_the_part(tmp_path, files, monkeypatch, code, expected):
    from app.core import usb_copy

    def fsync(fd):
        raise OSError(code, os.strerror(code))

    monkeypatch.setattr(usb_copy, "os", _Os(fsync=fsync))
    job = _job(tmp_path)
    assert _failure(_copy, job, files.src, files.dest) == expected
    assert list(files.out.iterdir()) == [] and job.done == 0


@pytest.mark.unit
def test_a_close_that_fails_is_usb_write_and_the_part_is_closed_and_removed(tmp_path, files, monkeypatch):
    from app.core import usb_copy

    closes = []

    def close(fd):
        closes.append(fd)
        if len(closes) == 1:
            raise OSError(errno.EIO, "Input/output error")
        os.close(fd)

    monkeypatch.setattr(usb_copy, "os", _Os(close=close))
    job = _job(tmp_path)
    assert _failure(_copy, job, files.src, files.dest) == "usb_write"
    # The written file's close failed, was tried again, then the source was closed.
    assert len(closes) == 3 and closes[0] == closes[1] and closes[2] != closes[0]
    assert list(files.out.iterdir()) == []


@pytest.mark.unit
def test_a_rename_that_fails_removes_the_part(tmp_path, files, monkeypatch):
    from app.core import usb_copy

    def rename(a, b):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(usb_copy, "os", _Os(rename=rename))
    job = _job(tmp_path)
    assert _failure(_copy, job, files.src, files.dest) == "usb_write"
    assert list(files.out.iterdir()) == [] and job.done == 0


@pytest.mark.unit
def test_a_part_that_cannot_be_removed_leaves_the_first_failure(tmp_path, files, monkeypatch):
    from app.core import usb_copy

    def rename(a, b):
        raise OSError(errno.ENOSPC, "No space left on device")

    def unlink(path):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(usb_copy, "os", _Os(rename=rename, unlink=unlink))
    job = _job(tmp_path)
    assert _failure(_copy, job, files.src, files.dest) == "usb_full"
    assert [p.name for p in files.out.iterdir()] == ["dest.bin.part"]


@pytest.mark.unit
def test_a_source_that_cannot_be_opened_is_usb_read(tmp_path, files):
    def opener(src):
        raise PermissionError(13, "Permission denied")

    assert _failure(_copy, _job(tmp_path, opener), files.src, files.dest) == "usb_read"


# ---------------------------------------------------------------------------
# The job (_work)
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_mountpoint_already_there_is_usb_mount_and_nothing_is_mounted(unit, drives):
    _project, volume = _volume(unit, captures=1)
    (drives.base / "STICK").mkdir()
    _failed(_run(unit, volume["id"]), "usb_mount")
    assert [c for c in drives.calls if c[0] in ("mount", "umount")] == []


@pytest.mark.unit
def test_free_space_that_cannot_be_read_is_usb_write(unit, drives, monkeypatch):
    from app.core import usb_copy

    def unreadable(path):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(usb_copy, "_allocation_unit", unreadable)
    _project, volume = _volume(unit, captures=1)
    _failed(_run(unit, volume["id"]), "usb_write")
    assert _mounted_and_unmounted(drives)


@pytest.mark.unit
def test_a_copy_that_wrote_nothing_is_the_sources_empty(unit, drives, monkeypatch):
    from app.core import usb_copy

    def gone(self, src):
        raise FileNotFoundError(src)

    monkeypatch.setattr(usb_copy._VolumeSource, "open", gone)
    _project, volume = _volume(unit, captures=1)
    status = _run(unit, volume["id"])
    _failed(status, "usb_volume_empty")
    assert status["skipped"]["missing"] > 0
    assert _mounted_and_unmounted(drives)


@pytest.mark.unit
def test_a_verifying_source_with_a_file_not_read_back_is_usb_read(unit, drives, monkeypatch):
    from app.core import usb_copy

    monkeypatch.setattr(usb_copy._VolumeSource, "verify", True)
    _project, volume = _volume(unit, captures=1)
    _failed(_run(unit, volume["id"]), "usb_read")
    assert _mounted_and_unmounted(drives)


@pytest.mark.unit
def test_anything_else_the_copy_raises_is_usb_write_and_logged(unit, drives, monkeypatch, caplog):
    from app.core import usb_copy

    def boom(*args):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(usb_copy, "_copy_one", boom)
    _project, volume = _volume(unit, captures=1)
    with caplog.at_level(logging.ERROR, logger="app.core.usb_copy"):
        _failed(_run(unit, volume["id"]), "usb_write")
    assert _mounted_and_unmounted(drives)
    assert any(r.getMessage().startswith("USB copy ") and r.getMessage().endswith(" failed")
               for r in caplog.records)


@pytest.mark.unit
def test_folders_that_cannot_be_synced_are_usb_write_and_the_drive_unmounted(unit, drives, monkeypatch):
    from app.core import usb_copy

    def unsyncable(path):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(usb_copy, "_fsync_dir", unsyncable)
    _project, volume = _volume(unit, captures=1)
    status = _run(unit, volume["id"])
    _failed(status, "usb_write")
    assert status["unmounted"] is True and status["done"] == status["total"]
    assert _mounted_and_unmounted(drives)


@pytest.mark.unit
def test_a_removal_after_the_copy_that_raises_leaves_the_copy_done(unit, drives, monkeypatch, caplog):
    from app.core import usb_copy

    def fails(self, db, job):
        raise RuntimeError("cannot remove")

    monkeypatch.setattr(usb_copy._VolumeSource, "after", fails)
    _project, volume = _volume(unit, captures=1)
    with caplog.at_level(logging.ERROR, logger="app.core.usb_copy"):
        status = _run(unit, volume["id"])
    assert status["state"] == "done" and status["error"] is None
    assert any(r.getMessage().startswith("The removal after USB copy ") for r in caplog.records)


@pytest.mark.unit
def test_a_start_and_an_end_that_cannot_be_logged_leave_the_copy_done(unit, drives, monkeypatch, caplog):
    from app.core import usb_copy

    def cannot(*args, **kwargs):
        raise RuntimeError("no log")

    monkeypatch.setattr(usb_copy, "_log", cannot)
    _project, volume = _volume(unit, captures=1)
    with caplog.at_level(logging.ERROR, logger="app.core.usb_copy"):
        status = _run(unit, volume["id"])
    assert status["state"] == "done" and status["error"] is None
    messages = [r.getMessage() for r in caplog.records]
    assert any(m.startswith("The start of USB copy ") for m in messages)
    assert any(m.startswith("The end of USB copy ") for m in messages)
    assert _on_drive(drives)


@pytest.mark.unit
def test_a_stored_file_that_cannot_be_looked_at_is_usb_read_before_any_mount(unit, drives, monkeypatch):
    from app.core import usb_copy

    def lstat(path, *args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(usb_copy, "os", _Os(lstat=lstat))
    _project, volume = _volume(unit, captures=1)
    _failed(_run(unit, volume["id"]), "usb_read")
    assert [c for c in drives.calls if c[0] in ("mount", "umount")] == []


# ---------------------------------------------------------------------------
# The start (UsbCopyRegistry.start)
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_start_for_a_volume_not_there_is_not_found_and_holds_nothing(unit, drives):
    from fastapi import HTTPException

    from app.core import usb_copy_registry
    from app.core.export_jobs import export_jobs

    gone = SimpleNamespace(id=987654, testing=True)
    with pytest.raises(HTTPException) as caught:
        usb_copy_registry.usb_copies.start(unit.db, gone, "sda1", "testing")
    assert caught.value.status_code == 404
    assert usb_copy_registry.usb_copies.running() is None
    assert export_jobs.copying([gone.id]) is False
