"""The testing account's writer and the testing directories' removal, called directly.

_write_account: what a creation and each kind of change write, log and do
to token_version, and the refusal of a username another user holds.
_rmdir_up: which directories go (empty, known, inside a testing directory,
not symlinks), bottom-up, and what is reported left.

    python -m pytest tests/unit/test_testing_space_writers.py

Version: 0.5.0
"""

import os

import pytest


def _logs(db, action):
    from app.models.system_log import SystemLog
    db.expire_all()
    return [(r.actor, r.subject, r.detail) for r in db.query(SystemLog).filter(SystemLog.action == action)]


def _account(db, **kw):
    from app.core import testing_space as ts
    account = ts._write_account(db, None, actor="jefa", username="pruebas", hashed_password="h0", **kw)
    db.commit()
    return account


# ---------------------------------------------------------------------------
# _write_account
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_creation_is_active_with_version_0_and_logged(db_session):
    account = _account(db_session)
    assert (account.username, account.hashed_password, account.role, account.is_active,
            account.token_version) == ("pruebas", "h0", "testing", True, 0)
    assert _logs(db_session, "testing_account_created") == [("jefa", "pruebas", "role testing, active")]
    assert _logs(db_session, "testing_account_changed") == []


@pytest.mark.unit
def test_a_new_username_and_password_are_logged_together_and_end_the_sessions(db_session):
    from app.core import testing_space as ts
    account = _account(db_session)
    ts._write_account(db_session, account, actor="jefa", username="otra", hashed_password="h1")
    db_session.commit()
    db_session.refresh(account)
    assert (account.username, account.hashed_password, account.token_version) == ("otra", "h1", 1)
    assert _logs(db_session, "testing_account_changed") == [("jefa", "otra", "username pruebas -> otra; password")]


@pytest.mark.unit
def test_the_same_username_is_no_change(db_session):
    from app.core import testing_space as ts
    account = _account(db_session)
    ts._write_account(db_session, account, actor="jefa", username="pruebas")
    db_session.commit()
    db_session.refresh(account)
    assert account.token_version == 0
    assert _logs(db_session, "testing_account_changed") == []


@pytest.mark.unit
def test_going_inactive_ends_the_sessions_and_logs_nothing_here(db_session):
    from app.core import testing_space as ts
    account = _account(db_session)
    ts._write_account(db_session, account, actor="jefa", active=False)
    db_session.commit()
    db_session.refresh(account)
    assert (account.is_active, account.token_version) == (False, 1)
    assert _logs(db_session, "testing_account_changed") == []


@pytest.mark.unit
@pytest.mark.parametrize("before, after, version", [(False, True, 0), (True, True, 0), (False, False, 0)])
def test_other_active_changes_leave_the_version(db_session, before, after, version):
    from app.core import testing_space as ts
    account = _account(db_session)
    account.is_active = before
    db_session.commit()
    ts._write_account(db_session, account, actor="jefa", active=after)
    db_session.commit()
    db_session.refresh(account)
    assert (account.is_active, account.token_version) == (after, version)


@pytest.mark.unit
@pytest.mark.parametrize("existing", [False, True])
def test_a_username_another_user_holds_is_refused(db_session, existing):
    from app.core import testing_space as ts
    from app.models.user import User
    db_session.add(User(username="ana", hashed_password="x", role="operator"))
    db_session.commit()
    account = _account(db_session) if existing else None
    with pytest.raises(ts.SpaceRefused) as refused:
        ts._write_account(db_session, account, actor="jefa", username="ana", hashed_password="h1")
    assert (refused.value.status, refused.value.code) == (409, ts.USERNAME_TAKEN)
    if existing:
        db_session.refresh(account)
        assert (account.username, account.hashed_password) == ("pruebas", "h0")


# ---------------------------------------------------------------------------
# _rmdir_up
# ---------------------------------------------------------------------------

def _roots(tmp_path):
    root = tmp_path / "projects"
    root.mkdir()
    return root, [(root, None)]


@pytest.mark.unit
def test_empty_known_subdirectories_and_parents_go_bottom_up(tmp_path):
    from app.core import testing_space_files
    root, roots = _roots(tmp_path)
    directory = root / "captua-testing-1"
    (directory / "images" / "main").mkdir(parents=True)
    (directory / "captures").mkdir()
    (directory / "a" / "b").mkdir(parents=True)
    left = []
    testing_space_files._rmdir_up([str(directory)], [str(directory / "a" / "b")], roots, left)
    assert left == []
    assert not directory.exists()


@pytest.mark.unit
def test_a_directory_with_a_file_is_left_and_reported(tmp_path):
    from app.core import testing_space_files
    root, roots = _roots(tmp_path)
    directory = root / "captua-testing-1"
    (directory / "captures").mkdir(parents=True)
    (directory / "previews").mkdir()
    (directory / "captures" / "keep.jpg").write_bytes(b"x")
    left = []
    testing_space_files._rmdir_up([str(directory)], [], roots, left)
    assert left == [f"{directory}: not empty, left"]
    assert (directory / "captures" / "keep.jpg").exists()
    assert not (directory / "previews").exists()


@pytest.mark.unit
def test_symlinks_are_not_followed(tmp_path):
    from app.core import testing_space_files
    root, roots = _roots(tmp_path)
    outside = tmp_path / "outside"
    (outside / "inner").mkdir(parents=True)
    directory = root / "captua-testing-1"
    directory.mkdir()
    (directory / "captures").symlink_to(outside / "inner", target_is_directory=True)
    linked = root / "captua-testing-2"
    linked.symlink_to(outside, target_is_directory=True)
    left = []
    testing_space_files._rmdir_up([str(directory), str(linked)], [], roots, left)
    assert left == [f"{directory}: not empty, left", f"{linked}: a symlink, not followed"]
    assert (outside / "inner").is_dir()
    assert os.path.islink(directory / "captures")


@pytest.mark.unit
def test_a_directory_outside_the_testing_namespace_is_kept(tmp_path):
    from app.core import testing_space_files
    root, roots = _roots(tmp_path)
    directory = root / "real-project"
    (directory / "captures").mkdir(parents=True)
    left = []
    testing_space_files._rmdir_up([str(directory)], [], roots, left)
    # The subdirectory fails the testing-place check and stays; the directory itself is not empty.
    assert (directory / "captures").is_dir()
    assert left == [f"{directory}: not empty, left"]


@pytest.mark.unit
def test_a_directory_already_gone_is_not_reported(tmp_path):
    from app.core import testing_space_files
    root, roots = _roots(tmp_path)
    left = []
    testing_space_files._rmdir_up([str(root / "captua-testing-9")], [], roots, left)
    assert left == []
