"""The migration that adds quick scan: `users.quick_scan`, the `quick_scan` role value, and the two tables.

* `users.quick_scan` (Boolean, NOT NULL, server default false): every
  existing account is created without quick scan.
* `check_user_role` gains `quick_scan`.
* `quick_scan_sessions` and `quick_scan_images`, with at most one open
  session per owner (`uq_quick_scan_one_open_per_owner`) and unique
  numbers within a session.

Downgrade refuses while a session exists or an account has the role, and
otherwise drops the tables and the column and narrows the role check.

    python -m pytest tests/unit/test_quick_scan_migration.py

Version: 0.5.0
"""

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa

BACKEND_ROOT = Path(__file__).resolve().parents[2]
VERSIONS = BACKEND_ROOT / "alembic" / "versions"
REVISION = "a9c3e5f7b2d4"
PARENT = "f8b2d4e6a0c1"


def _load_migration():
    [path] = VERSIONS.glob(f"{REVISION}_*.py")
    spec = importlib.util.spec_from_file_location("quick_scan_migration", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(engine, fn):
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            fn()


def _engine(tmp_path):
    """`users` as the parent revision has it (the columns the migration touches), with one account."""
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    md = sa.MetaData()
    sa.Table("users", md,
             sa.Column("id", sa.Integer, primary_key=True),
             sa.Column("username", sa.String(150), nullable=False, unique=True),
             sa.Column("role", sa.String(50), nullable=False),
             sa.CheckConstraint("role IN ('admin','operator','reviewer','testing')", name="check_user_role"))
    md.create_all(engine)
    with engine.begin() as conn:
        conn.execute(sa.text("INSERT INTO users (id, username, role) VALUES (1, 'ana', 'operator')"))
    return engine


@pytest.mark.unit
def test_it_follows_the_focal_length_revision_on_the_one_line_of_revisions():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    mod = _load_migration()
    assert (mod.revision, mod.down_revision) == (REVISION, PARENT)
    script = ScriptDirectory.from_config(Config(str(BACKEND_ROOT / "alembic.ini")))
    [head] = script.get_heads()
    assert REVISION in {r.revision for r in script.walk_revisions(base="base", head=head)}


@pytest.mark.unit
def test_upgrade_adds_the_flag_off_the_role_value_and_the_tables(tmp_path):
    mod = _load_migration()
    engine = _engine(tmp_path)
    _run(engine, mod.upgrade)
    with engine.begin() as conn:
        assert conn.execute(sa.text("SELECT quick_scan FROM users WHERE id = 1")).scalar() in (0, False)
        conn.execute(sa.text("INSERT INTO users (id, username, role) VALUES (2, 'solo', 'quick_scan')"))
    tables = set(sa.inspect(engine).get_table_names())
    assert {"quick_scan_sessions", "quick_scan_images"} <= tables
    columns = {c["name"]: c for c in sa.inspect(engine).get_columns("quick_scan_sessions")}
    assert columns["hold_activity_at"]["nullable"] is True
    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as conn:
            conn.execute(sa.text("INSERT INTO users (id, username, role) VALUES (3, 'x', 'visitor')"))


@pytest.mark.unit
def test_one_open_session_per_owner_and_unique_numbers(tmp_path):
    mod = _load_migration()
    engine = _engine(tmp_path)
    _run(engine, mod.upgrade)
    row = ("INSERT INTO quick_scan_sessions (id, owner_id, owner_username, root, started_at, last_activity_at, "
           "next_seq, state) VALUES (:id, 1, 'ana', '/r', '2026-12-04', '2026-12-04', 1, :state)")
    with engine.begin() as conn:
        conn.execute(sa.text(row), {"id": "a" * 32, "state": "open"})
        conn.execute(sa.text(row), {"id": "b" * 32, "state": "removing"})
    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as conn:
            conn.execute(sa.text(row), {"id": "c" * 32, "state": "open"})
    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as conn:
            conn.execute(sa.text(row), {"id": "d" * 32, "state": "done"})
    image = ("INSERT INTO quick_scan_images (session_id, seq, capture_no, side, filename, thumbnail, size, sha256, "
             "created_at) VALUES (:s, :seq, 1, 'left', '0001.jpg', '0001.jpg', 1, 'x', '2026-12-04')")
    with engine.begin() as conn:
        conn.execute(sa.text(image), {"s": "a" * 32, "seq": 1})
    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as conn:
            conn.execute(sa.text(image), {"s": "a" * 32, "seq": 1})


@pytest.mark.unit
def test_the_models_match_the_migration():
    from app.models.quick_scan import QuickScanImage, QuickScanSession
    from app.models.user import User

    assert User.__table__.c.quick_scan.nullable is False
    assert "quick_scan" in str([c.sqltext for c in User.__table__.constraints
                                if getattr(c, "name", None) == "check_user_role"][0])
    assert QuickScanSession.__table__.c.id.type.length == 32
    assert QuickScanSession.__table__.c.owner_id.nullable is True
    assert QuickScanSession.__table__.c.hold_activity_at.nullable is True
    assert {c.name for c in QuickScanImage.__table__.columns} == {
        "id", "session_id", "seq", "capture_no", "side", "filename", "thumbnail", "size", "sha256",
        "client_capture_id", "created_at"}


@pytest.mark.unit
def test_downgrade_refuses_while_a_session_exists_and_otherwise_restores(tmp_path):
    mod = _load_migration()
    engine = _engine(tmp_path)
    _run(engine, mod.upgrade)
    with engine.begin() as conn:
        conn.execute(sa.text(
            "INSERT INTO quick_scan_sessions (id, owner_id, owner_username, root, started_at, last_activity_at, "
            "next_seq, state) VALUES (:id, 1, 'ana', '/r', '2026-12-04', '2026-12-04', 1, 'open')"), {"id": "a" * 32})
    with pytest.raises(RuntimeError, match="quick scan"):
        _run(engine, mod.downgrade)
    with engine.begin() as conn:
        conn.execute(sa.text("DELETE FROM quick_scan_sessions"))
    _run(engine, mod.downgrade)
    assert "quick_scan" not in {c["name"] for c in sa.inspect(engine).get_columns("users")}
    assert not {"quick_scan_sessions", "quick_scan_images"} & set(sa.inspect(engine).get_table_names())
    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as conn:
            conn.execute(sa.text("INSERT INTO users (id, username, role) VALUES (2, 'solo', 'quick_scan')"))
