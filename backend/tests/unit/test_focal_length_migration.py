"""The migration that adds the focal length warnings and their notice to `records`.

Four nullable columns: `focal_length_warnings` (JSON, the record's flag),
`focal_length_notice_at`, `focal_length_dismissed_at` and
`focal_length_dismissed_by`. A record that exists before the revision keeps
every column null: nothing is backfilled. Downgrade drops the four and
keeps the records.

Run with: python -m pytest tests/unit/test_focal_length_migration.py

Version: 0.5.0
"""

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa

BACKEND_ROOT = Path(__file__).resolve().parents[2]
VERSIONS = BACKEND_ROOT / "alembic" / "versions"
REVISION = "f8b2d4e6a0c1"
PARENT = "c4e6a8b0d2f3"
COLUMNS = {"focal_length_warnings", "focal_length_notice_at", "focal_length_dismissed_at",
           "focal_length_dismissed_by"}


def _load_migration():
    [path] = VERSIONS.glob(f"{REVISION}_*.py")
    spec = importlib.util.spec_from_file_location("focal_length_migration", path)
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
    """`records` with a column the migration works beside, and one row."""
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    md = sa.MetaData()
    sa.Table("records", md,
             sa.Column("id", sa.Integer, primary_key=True),
             sa.Column("title", sa.String(255), nullable=False))
    md.create_all(engine)
    with engine.begin() as conn:
        conn.execute(sa.text("INSERT INTO records (id, title) VALUES (1, 'r')"))
    return engine


def _columns(engine):
    return {c["name"] for c in sa.inspect(engine).get_columns("records")}


@pytest.mark.unit
def test_it_follows_the_rejection_side_revision():
    mod = _load_migration()
    assert (mod.revision, mod.down_revision) == (REVISION, PARENT)


@pytest.mark.unit
def test_the_models_columns_match_the_migration():
    from app.models.record import Record
    for name in COLUMNS:
        assert Record.__table__.c[name].nullable is True
    assert isinstance(Record.__table__.c.focal_length_warnings.type, sa.JSON)
    assert Record.__table__.c.focal_length_dismissed_by.type.length == 255


@pytest.mark.unit
def test_upgrade_adds_the_columns_null_for_existing_records(tmp_path):
    mod = _load_migration()
    engine = _engine(tmp_path)
    _run(engine, mod.upgrade)
    assert COLUMNS <= _columns(engine)
    with engine.connect() as conn:
        row = conn.execute(sa.text(
            "SELECT focal_length_warnings, focal_length_notice_at, focal_length_dismissed_at, "
            "focal_length_dismissed_by FROM records WHERE id = 1")).one()
    assert tuple(row) == (None, None, None, None)


@pytest.mark.unit
def test_downgrade_drops_the_columns_and_keeps_the_record(tmp_path):
    mod = _load_migration()
    engine = _engine(tmp_path)
    _run(engine, mod.upgrade)
    _run(engine, mod.downgrade)
    assert not (COLUMNS & _columns(engine))
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM records")).scalar() == 1
