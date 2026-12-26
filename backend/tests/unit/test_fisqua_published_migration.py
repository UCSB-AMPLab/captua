"""The migration that records which manifest Fisqua published (NEH-517).

One nullable column on `fisqua_status`, `published_manifest_id`
(String(36)). A status row already at `published` with a manifest id takes
that id; every other row keeps it null. Downgrade drops it and keeps the
status rows.

Run with: python -m pytest tests/unit/test_fisqua_published_migration.py

Version: 0.5.1
"""

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa

BACKEND_ROOT = Path(__file__).resolve().parents[2]
VERSIONS = BACKEND_ROOT / "alembic" / "versions"
REVISION = "c1e3a5b7d9f2"
PARENT = "b2d4f6a8c0e5"


def _load_migration():
    [path] = VERSIONS.glob(f"{REVISION}_*.py")
    spec = importlib.util.spec_from_file_location("fisqua_published_migration", path)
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
    """`fisqua_status` with the columns the migration works beside, and one row."""
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    md = sa.MetaData()
    sa.Table("fisqua_status", md,
             sa.Column("volume_id", sa.Integer, primary_key=True),
             sa.Column("manifest_id", sa.String(36), nullable=True),
             sa.Column("status", sa.Text, nullable=True),
             sa.Column("status_checked_at", sa.DateTime, nullable=False))
    md.create_all(engine)
    with engine.begin() as conn:
        conn.execute(sa.text("INSERT INTO fisqua_status (volume_id, manifest_id, status, status_checked_at) "
                             "VALUES (1, 'm-1', 'published', CURRENT_TIMESTAMP)"))
    return engine


def _columns(engine):
    return {c["name"] for c in sa.inspect(engine).get_columns("fisqua_status")}


@pytest.mark.unit
def test_it_follows_the_sharpness_score_as_the_one_head():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    mod = _load_migration()
    assert (mod.revision, mod.down_revision) == (REVISION, PARENT)
    script = ScriptDirectory.from_config(Config(str(BACKEND_ROOT / "alembic.ini")))
    assert script.get_heads() == [REVISION]


@pytest.mark.unit
def test_the_models_column_matches_the_migration():
    from app.models.fisqua import FisquaStatus
    column = FisquaStatus.__table__.c.published_manifest_id
    assert column.nullable is True
    assert isinstance(column.type, sa.String) and column.type.length == 36


@pytest.mark.unit
def test_upgrade_adds_the_column(tmp_path):
    mod = _load_migration()
    engine = _engine(tmp_path)
    _run(engine, mod.upgrade)
    assert "published_manifest_id" in _columns(engine)
    with engine.begin() as conn:
        conn.execute(sa.text("UPDATE fisqua_status SET published_manifest_id = 'm-9'"))
        assert conn.execute(sa.text("SELECT published_manifest_id FROM fisqua_status")).scalar() == "m-9"


@pytest.mark.unit
def test_downgrade_drops_the_column_and_keeps_the_rows(tmp_path):
    mod = _load_migration()
    engine = _engine(tmp_path)
    _run(engine, mod.upgrade)
    _run(engine, mod.downgrade)
    assert "published_manifest_id" not in _columns(engine)
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT status FROM fisqua_status")).scalar() == "published"


@pytest.mark.unit
def test_upgrade_backfills_volumes_already_published(tmp_path):
    """A row the poll left at `published` before the revision is protected from the first request after it."""
    mod = _load_migration()
    engine = _engine(tmp_path)
    with engine.begin() as conn:
        conn.execute(sa.text("INSERT INTO fisqua_status (volume_id, manifest_id, status, status_checked_at) VALUES "
                             "(2, 'm-2', 'running', CURRENT_TIMESTAMP), "
                             "(3, NULL, 'published', CURRENT_TIMESTAMP), "
                             "(4, 'm-4', 'refused', CURRENT_TIMESTAMP)"))
    _run(engine, mod.upgrade)
    with engine.connect() as conn:
        rows = dict(conn.execute(sa.text("SELECT volume_id, published_manifest_id FROM fisqua_status")).all())
    assert rows == {1: "m-1", 2: None, 3: None, 4: None}
