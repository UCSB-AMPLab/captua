"""Offsite settings: the stick file's and the gates' less travelled refusals.

test_offsite_settings.py reads the stick file and runs the gates along
their usual paths. This file pins the rest, one refusal each: a stick file
that cannot be looked at, one that is not a regular file once opened, one
whose read fails, one that grew past the limit between its stat and its
read, one holding a NUL; and the gates for a running offsite job and for
the offsite hold.

    python -m pytest tests/unit/test_offsite_settings_branches.py

Version: 0.5.0
"""

import os
from types import SimpleNamespace

import pytest

from tests.unit.test_offsite_settings import (  # noqa: F401  (script, stick, unit and wired are fixtures)
    file_text, form, refusal, script, stick, unit, wired,
)


class _Os:
    """The os module, with the calls a test names replaced."""

    def __init__(self, **replaced):
        self._replaced = replaced

    def __getattr__(self, name):
        return self._replaced.get(name, getattr(os, name))


def _read_with(stick_dir, monkeypatch, **replaced):
    """read_stick on the stick, with offsite_settings seeing `replaced` in place of those os calls."""
    from app.core import offsite_settings

    opened = offsite_settings.open_stick(stick_dir, stick_dir.parent)
    monkeypatch.setattr(offsite_settings, "os", _Os(**replaced))
    try:
        return offsite_settings.read_stick(opened)
    finally:
        monkeypatch.setattr(offsite_settings, "os", os)
        opened.close()


def test_a_stick_file_that_cannot_be_looked_at_is_unreadable(stick, monkeypatch):
    (stick / "captua-offsite.txt").write_text(file_text())

    def stat(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    assert refusal(_read_with, stick, monkeypatch, stat=stat).code == "file_unreadable"


def test_a_stick_file_that_is_not_regular_once_opened_is_refused(stick, monkeypatch):
    (stick / "captua-offsite.txt").write_text(file_text())
    directory = os.stat(stick)
    assert refusal(_read_with, stick, monkeypatch, fstat=lambda fd: directory).code == "file_not_regular"


def test_a_stick_file_whose_read_fails_is_unreadable_and_closed(stick, monkeypatch):
    (stick / "captua-offsite.txt").write_text(file_text())
    closed = []

    def read(fd, size):
        raise OSError(5, "Input/output error")

    def close(fd):
        closed.append(fd)
        os.close(fd)

    assert refusal(_read_with, stick, monkeypatch, read=read, close=close).code == "file_unreadable"
    assert len(closed) == 1


def test_a_stick_file_that_grew_past_the_limit_after_its_stat_is_too_large(stick, monkeypatch):
    from app.core import offsite_settings

    (stick / "captua-offsite.txt").write_text(file_text() + "#" * offsite_settings.MAX_FILE_BYTES)

    def stat(*args, **kwargs):
        found = os.stat(*args, **kwargs)
        return SimpleNamespace(st_mode=found.st_mode, st_size=10)

    assert refusal(_read_with, stick, monkeypatch, stat=stat).code == "file_too_large"


def test_a_stick_file_holding_a_nul_is_not_text(stick):
    from tests.unit.test_offsite_settings import read

    (stick / "captua-offsite.txt").write_text(file_text() + "#\x00\n")
    assert refusal(read, stick).code == "file_not_text"


def test_the_stick_files_identity_is_recorded(stick):
    from app.core import offsite_settings

    path = stick / "captua-offsite.txt"
    path.write_text(file_text())
    opened = offsite_settings.open_stick(stick, stick.parent)
    try:
        assert opened.identity is None
        offsite_settings.read_stick(opened)
        found = os.stat(path)
        assert opened.identity == (found.st_dev, found.st_ino)
    finally:
        opened.close()


def test_a_running_offsite_job_refuses_the_save(wired, db_session):
    from app.core import offsite_settings, unit_activity

    unit_activity.enter(unit_activity.OFFSITE_JOB)
    try:
        refused = refusal(offsite_settings.save_form, db_session, form(), replace=False, actor="admin1")
    finally:
        unit_activity.leave(unit_activity.OFFSITE_JOB)
    assert refused.code == "offsite_job_running"
    assert not wired.script.ran and wired.lister.calls == []


def test_the_offsite_hold_refuses_the_save(wired, db_session, monkeypatch):
    from app.core import offsite_hold, offsite_settings

    monkeypatch.setattr(offsite_hold, "is_held", lambda: True)
    refused = refusal(offsite_settings.save_form, db_session, form(), replace=False, actor="admin1")
    assert refused.code == "offsite_held"
    assert not wired.script.ran and wired.lister.calls == []
