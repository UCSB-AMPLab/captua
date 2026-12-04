"""The migration that adds `record_rejections.side`: which image of a pair Fisqua rejected.

Contract 1.3 §9.5 gives `side` on Fisqua's rejection of an opening with two
images: "left", "right" or "both", the image roles of the pair. A nullable
String(5), held to those values or null by `check_record_rejection_side`;
null is a rejection of the whole opening, as every rejection written before
this revision and every rejection made on the unit is. Upgrade adds the
column and the check; downgrade drops both.

Run with: python -m pytest tests/unit/test_rejection_side_migration.py

Version: 0.4.1
"""

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

BACKEND_ROOT = Path(__file__).resolve().parents[2]
VERSIONS = BACKEND_ROOT / "alembic" / "versions"
REVISION = "c4e6a8b0d2f3"
PARENT = "e3a5c7e9f1b2"


def _load_migration():
    [path] = VERSIONS.glob(f"{REVISION}_*.py")
    spec = importlib.util.spec_from_file_location("rejection_side_migration", path)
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
    """`record_rejections` with the columns the migration works beside, and one row."""
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    md = sa.MetaData()
    sa.Table("record_rejections", md,
             sa.Column("id", sa.Integer, primary_key=True),
             sa.Column("record_id", sa.Integer, nullable=False),
             sa.Column("predefined_reason", sa.String(20), nullable=False))
    md.create_all(engine)
    with engine.begin() as conn:
        conn.execute(sa.text("INSERT INTO record_rejections (id, record_id, predefined_reason) "
                             "VALUES (1, 1, 'blur')"))
    return engine


def _columns(engine):
    return {c["name"] for c in sa.inspect(engine).get_columns("record_rejections")}


def _set(engine, value):
    with engine.begin() as conn:
        conn.execute(sa.text("UPDATE record_rejections SET side = :v WHERE id = 1"), {"v": value})


@pytest.mark.unit
def test_it_follows_the_unit_mode_set_by_revision():
    mod = _load_migration()
    assert (mod.revision, mod.down_revision) == (REVISION, PARENT)


@pytest.mark.unit
def test_the_models_column_matches_the_migration():
    from app.models.record import RecordRejection
    col = RecordRejection.__table__.c.side
    assert col.nullable is True and col.type.length == 5
    checks = {c.name: str(c.sqltext) for c in RecordRejection.__table__.constraints
              if isinstance(c, sa.CheckConstraint)}
    assert checks["check_record_rejection_side"] == _load_migration().CHECK


@pytest.mark.unit
def test_upgrade_adds_the_column_null_and_holds_it_to_the_three_sides(tmp_path):
    mod = _load_migration()
    engine = _engine(tmp_path)
    _run(engine, mod.upgrade)

    assert "side" in _columns(engine)
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT side FROM record_rejections WHERE id = 1")).scalar() is None
    for good in ("left", "right", "both", None):
        _set(engine, good)
    for bad in ("LEFT", "single", ""):
        with pytest.raises(IntegrityError):
            _set(engine, bad)


@pytest.mark.unit
def test_downgrade_drops_the_column_and_keeps_the_rejection(tmp_path):
    mod = _load_migration()
    engine = _engine(tmp_path)
    _run(engine, mod.upgrade)
    _set(engine, "left")
    _run(engine, mod.downgrade)

    assert "side" not in _columns(engine)
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM record_rejections")).scalar() == 1
    _run(engine, mod.upgrade)
    assert "side" in _columns(engine)
