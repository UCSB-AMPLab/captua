"""The migration that adds each image's sharpness score to `record_images`.

One nullable column, `sharpness` (a float). An image that exists before the
revision keeps it null: nothing is backfilled. Downgrade drops it and keeps
the images.

Run with: python -m pytest tests/unit/test_sharpness_migration.py

Version: 0.5.0
"""

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa

BACKEND_ROOT = Path(__file__).resolve().parents[2]
VERSIONS = BACKEND_ROOT / "alembic" / "versions"
REVISION = "b2d4f6a8c0e5"
PARENT = "600735f4205d"


def _load_migration():
    [path] = VERSIONS.glob(f"{REVISION}_*.py")
    spec = importlib.util.spec_from_file_location("sharpness_migration", path)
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
    """`record_images` with a column the migration works beside, and one row."""
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    md = sa.MetaData()
    sa.Table("record_images", md,
             sa.Column("id", sa.Integer, primary_key=True),
             sa.Column("filename", sa.String(255), nullable=False))
    md.create_all(engine)
    with engine.begin() as conn:
        conn.execute(sa.text("INSERT INTO record_images (id, filename) VALUES (1, 'a.jpg')"))
    return engine


def _columns(engine):
    return {c["name"] for c in sa.inspect(engine).get_columns("record_images")}


@pytest.mark.unit
def test_it_follows_the_volume_rename_on_the_one_line_of_revisions():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    mod = _load_migration()
    assert (mod.revision, mod.down_revision) == (REVISION, PARENT)
    script = ScriptDirectory.from_config(Config(str(BACKEND_ROOT / "alembic.ini")))
    [head] = script.get_heads()
    assert REVISION in {r.revision for r in script.walk_revisions(base="base", head=head)}


@pytest.mark.unit
def test_the_models_column_matches_the_migration():
    from app.models.record import RecordImage
    column = RecordImage.__table__.c.sharpness
    assert column.nullable is True
    assert isinstance(column.type, sa.Float)


@pytest.mark.unit
def test_upgrade_adds_the_column_null_for_existing_images(tmp_path):
    mod = _load_migration()
    engine = _engine(tmp_path)
    _run(engine, mod.upgrade)
    assert "sharpness" in _columns(engine)
    with engine.begin() as conn:
        assert conn.execute(sa.text("SELECT sharpness FROM record_images WHERE id = 1")).scalar() is None
        conn.execute(sa.text("UPDATE record_images SET sharpness = 0.25 WHERE id = 1"))
        assert conn.execute(sa.text("SELECT sharpness FROM record_images WHERE id = 1")).scalar() == 0.25


@pytest.mark.unit
def test_downgrade_drops_the_column_and_keeps_the_image(tmp_path):
    mod = _load_migration()
    engine = _engine(tmp_path)
    _run(engine, mod.upgrade)
    _run(engine, mod.downgrade)
    assert "sharpness" not in _columns(engine)
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT filename FROM record_images")).scalar() == "a.jpg"
