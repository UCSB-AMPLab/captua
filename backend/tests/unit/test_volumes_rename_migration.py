"""The rename of collections to volumes in the database (NEH-160), revision 600735f4205d.

- the revision follows ece9d464c1db and is the one head;
- the names: the expected objects of the previous head, the new names
  they take, and the models' names, which a fresh install gets;
- on SQLite: the upgrade renames the table, columns, constraints and
  indexes to what the models create, keeps every row, folds
  `collection_type` into `archival_metadata` (a JSON null counts as no
  metadata) or refuses; the downgrade restores the names and an empty
  column and leaves `archival_metadata` as it is, so a database whose
  `collection_type` is NULL everywhere comes back unchanged;
- on PostgreSQL (opt-in: DATABASE_* set to a server; CI selects these with
  `-k on_postgresql`): the released migrations build the previous head in a
  private schema; the upgrade, the downgrade and the upgrade again keep the
  rows, the sequence and a content fingerprint, the drift check finds
  nothing, a JSON null is folded as no metadata, the preflight refuses an
  unexpected object and changes nothing,
  and a duplicate stem is refused under the constraint name the frontend
  maps.

    python -m pytest tests/unit/test_volumes_rename_migration.py

Version: 0.5.0
"""

import hashlib
import importlib
import importlib.util
import json
import os
import re
import uuid
from contextlib import contextmanager
from pathlib import Path

import pytest
import sqlalchemy as sa

BACKEND_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_LIB = BACKEND_ROOT.parent / "frontend" / "src" / "lib"
REVISION = "600735f4205d"
PARENT = "ece9d464c1db"
MODEL_MODULES = ("record camera project volume user system_log project_member offsite_object fisqua "
                 "unit_settings capture_request adoption_request colour_card quick_scan").split()

# Every object the revision renames, by its new name: what a unit and a fresh install hold afterwards.
NEW_NAMES = {
    "volumes", "volumes_id_seq", "volumes_pkey", "volumes_filename_stem_key",
    "ix_volumes_id", "ix_volumes_name", "ix_volumes_external_id",
    "volumes_parent_volume_id_fkey", "volumes_project_id_fkey",
    "check_volume_parent", "check_volume_date_range", "check_volume_capture_counter",
    "check_volume_filename_stem_length", "check_volume_filename_stem_pattern",
    "check_volume_external_id_trimmed", "check_volume_testing_kept",
    "records_volume_id_fkey", "ix_records_volume_id",
    "record_status_changes_volume_id_fkey", "ix_record_status_changes_volume_id",
    "fisqua_outbox_volume_id_fkey", "ix_fisqua_outbox_volume_id",
    "fisqua_status_volume_id_fkey",
    "colour_card_sets_volume_id_fkey", "ix_colour_card_sets_volume_id", "colour_card_sets_volume_id_number_key",
    "capture_requests_volume_id_fkey",
}

# The rows put in every table the revision changes, in the previous head's names.
TS = "'2026-01-01 00:00:00'"
ROWS = [
    f"INSERT INTO projects (id, name, created_at) VALUES (1, 'Proyecto', {TS})",
    "INSERT INTO collections (id, name, project_id, parent_collection_id, created_at, filename_stem, collection_type,"
    f" archival_metadata) VALUES (1, 'Tomo 1', 1, NULL, {TS}, 'co-a-1', NULL, NULL)",
    "INSERT INTO collections (id, name, project_id, parent_collection_id, created_at, filename_stem, collection_type,"
    f" archival_metadata) VALUES (2, 'Tomo 2', NULL, 1, {TS}, 'co-a-2', 'box', '{{\"shelf\": \"A-3\"}}')",
    "INSERT INTO collections (id, name, project_id, parent_collection_id, created_at, filename_stem, collection_type,"
    f" archival_metadata) VALUES (3, 'Tomo 3', 1, NULL, {TS}, NULL, 'legajo', NULL)",
    f"INSERT INTO records (id, title, status, capture_mode, created_at, collection_id) VALUES (1, 'r1', 'captured', 'single', {TS}, 1)",
    f"INSERT INTO records (id, title, status, capture_mode, created_at, collection_id) VALUES (2, 'r2', 'in_review', 'dual', {TS}, 2)",
    "INSERT INTO record_status_changes (id, record_id, collection_id, from_status, to_status, changed_at)"
    f" VALUES (1, 2, 2, 'captured', 'in_review', {TS})",
    f"INSERT INTO fisqua_outbox (id, collection_id, manifest_id, created_at, state) VALUES (1, 1, 'm-1', {TS}, 'ready')",
    f"INSERT INTO fisqua_status (collection_id, status_checked_at) VALUES (1, {TS})",
    "INSERT INTO colour_card_sets (id, collection_id, number, capture_mode, cameras, opened_at)"
    f" VALUES (1, 1, 1, 'single', '[]', {TS})",
    "INSERT INTO capture_requests (id, client_capture_id, space, kind, collection_id, image_ids, request_fingerprint,"
    f" created_at) VALUES (1, 'c-1', 'real', 'single', 2, '[1]', 'f', {TS})",
]
TABLES = ("projects", "collections", "records", "record_status_changes", "fisqua_outbox", "fisqua_status",
          "colour_card_sets", "capture_requests")
COUNTS = {"projects": 1, "collections": 3, "records": 2, "record_status_changes": 1, "fisqua_outbox": 1,
          "fisqua_status": 1, "colour_card_sets": 1, "capture_requests": 1}


def through_the_rename(value):
    """`value` (a shape of strings, tuples and lists) with every name as revision 600735f4205d leaves it.

    A test of a released revision builds the schema of its time, under the
    old names; comparing that schema with the models goes through this.
    """
    if isinstance(value, str):
        return _load_migration().renamed(value)
    if isinstance(value, list):  # a sorted part of a shape: sorted again under the new names
        return sorted(through_the_rename(v) for v in value)
    if isinstance(value, tuple):
        return tuple(through_the_rename(v) for v in value)
    if isinstance(value, (set, frozenset)):
        return {through_the_rename(v) for v in value}
    if isinstance(value, dict):
        return {through_the_rename(k): through_the_rename(v) for k, v in value.items()}
    return value


def _load_migration():
    [path] = (BACKEND_ROOT / "alembic" / "versions").glob(f"{REVISION}_*.py")
    spec = importlib.util.spec_from_file_location("volumes_rename_migration", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _metadata():
    for name in MODEL_MODULES:
        importlib.import_module(f"app.models.{name}")
    from app.core.db import Base
    return Base.metadata


# Columns the models hold that revisions after this one add: a schema
# migrated only as far as this revision lacks them, and the drift guard
# leaves them out. b2d4f6a8c0e5 adds record_images.sharpness (NEH-302), and
# c1e3a5b7d9f2 fisqua_status.published_manifest_id (NEH-517).
LATER_COLUMNS = {("record_images", "sharpness"), ("fisqua_status", "published_manifest_id")}


def _without_later_columns(diffs):
    """compare_metadata's differences, less the add_column of each of LATER_COLUMNS."""
    return [d for d in diffs
            if not (isinstance(d, tuple) and d[0] == "add_column" and (d[2], d[3].name) in LATER_COLUMNS)]


def _run(engine, fn):
    """Run `fn` of a revision as alembic/env.py does: SQLite's foreign keys off around one transaction."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    from app.core.db import sqlite_foreign_keys_off

    with engine.connect() as conn:
        with sqlite_foreign_keys_off(conn):
            with conn.begin():
                with Operations.context(MigrationContext.configure(conn)):
                    fn()


def _table(name, upgraded):
    mod = _load_migration()
    return mod.renamed(name) if upgraded else name


def _fingerprint(engine, upgraded):
    """Per table: the row count and a hash of every row, with column names given in the previous head's form.

    `volumes.archival_metadata` and `collection_type` are left out: the
    revision moves one into the other. They are asserted on their own.
    """
    mod = _load_migration()
    out = {}
    with engine.connect() as conn:
        for table in TABLES:
            name = _table(table, upgraded)
            rows = conn.execute(sa.text(f'SELECT * FROM "{name}"')).mappings().all()
            normal = []
            for row in rows:
                item = {mod.restored(k) if upgraded else k: v for k, v in row.items()}
                item.pop("collection_type", None)
                if table == "collections":
                    item.pop("archival_metadata", None)
                normal.append(json.dumps(item, sort_keys=True, default=str))
            normal.sort()
            out[table] = (len(rows), hashlib.sha256("\n".join(normal).encode()).hexdigest())
    return out


def _type_and_metadata(engine, upgraded):
    """{id: (collection_type, archival_metadata as a dict or None)} of the volumes."""
    name = _table("collections", upgraded)
    columns = "id, archival_metadata" + ("" if upgraded else ", collection_type")
    with engine.connect() as conn:
        rows = conn.execute(sa.text(f'SELECT {columns} FROM "{name}" ORDER BY id')).all()
    out = {}
    for row in rows:
        meta = row[1]
        if isinstance(meta, str):
            meta = json.loads(meta)
        out[row[0]] = (None if upgraded else row[2], meta)
    return out


# ---------------------------------------------------------------------------
# The revision and its names
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_revision_follows_the_quick_scan_kept_time_on_the_one_line_of_revisions():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    mod = _load_migration()
    assert (mod.revision, mod.down_revision) == (REVISION, PARENT)
    script = ScriptDirectory.from_config(Config(str(BACKEND_ROOT / "alembic.ini")))
    [head] = script.get_heads()
    assert REVISION in {r.revision for r in script.walk_revisions(base="base", head=head)}


@pytest.mark.unit
def test_the_expected_objects_take_the_new_names():
    mod = _load_migration()
    old = (set(mod.EXPECTED_RELATIONS) | {n for _, n in mod.EXPECTED_INDEXES}
           | {n for _, n, _ in mod.EXPECTED_CONSTRAINTS})
    assert {mod.renamed(n) for n in old} == NEW_NAMES
    assert all("collection" in n for n in old)
    assert {mod.restored(n) for n in NEW_NAMES} == old
    # 27 named objects: 1 table, 1 sequence, 1 primary key, 2 unique constraints,
    # 7 other indexes, 8 foreign keys and 7 checks.
    kinds = [k for _, _, k in mod.EXPECTED_CONSTRAINTS]
    assert (kinds.count("p"), kinds.count("u"), kinds.count("f"), kinds.count("c")) == (1, 2, 8, 7)
    plain_indexes = {n for _, n in mod.EXPECTED_INDEXES} - {n for _, n, _ in mod.EXPECTED_CONSTRAINTS}
    assert len(plain_indexes) == 7 and len(NEW_NAMES) == 27
    assert {c for _, c in mod.EXPECTED_COLUMNS} == {"collection_type", "parent_collection_id", "collection_id"}
    assert {t for t, c in mod.EXPECTED_COLUMNS if c == "collection_id"} == set(mod.REFERENCING_TABLES)


@pytest.mark.unit
def test_the_models_name_every_object_as_the_migration_leaves_it():
    md = _metadata()
    tables = {t: md.tables[t] for t in ("volumes",) + _load_migration().REFERENCING_TABLES}
    names = set()
    for table in tables.values():
        names |= {c.name for c in table.constraints if c.name}
        names |= {i.name for i in table.indexes}
        for column in table.c:
            for fk in column.foreign_keys:
                assert fk.column.table.name != "collections"
    named = {n for n in names if "volume" in n}
    # The foreign keys the models leave unnamed, and the primary key, take
    # PostgreSQL's default names, which are in NEW_NAMES.
    assert named <= NEW_NAMES
    assert not [n for n in names if "collection" in n]
    assert "collections" not in md.tables
    for table in tables.values():
        assert not [c.name for c in table.c if "collection" in c.name]
    # The models' attributes have the columns' new names.
    from app.models.volume import Volume
    from app.models.record import Record
    assert Volume.parent_volume_id.property.columns[0].name == "parent_volume_id"
    assert Record.volume_id.property.columns[0].name == "volume_id"
    assert not hasattr(Volume, "collection_type")


# ---------------------------------------------------------------------------
# SQLite
# ---------------------------------------------------------------------------

def _shape(engine):
    """Every table as reflected: columns, named checks, uniques, foreign keys, indexes and primary key."""
    insp = sa.inspect(engine)
    out = {}
    for t in sorted(insp.get_table_names()):
        out[t] = (
            sorted((c["name"], str(c["type"]), c["nullable"]) for c in insp.get_columns(t)),
            sorted((c["name"], re.sub(r"\s+", " ", c["sqltext"]).strip()) for c in insp.get_check_constraints(t)),
            sorted((u["name"], tuple(u["column_names"])) for u in insp.get_unique_constraints(t)),
            sorted((f["name"] or "", tuple(f["constrained_columns"]), f["referred_table"],
                    (f.get("options") or {}).get("ondelete")) for f in insp.get_foreign_keys(t)),
            sorted((i["name"], tuple(i["column_names"]), bool(i["unique"])) for i in insp.get_indexes(t)),
            insp.get_pk_constraint(t)["constrained_columns"],
        )
    return out


def _sqlite_at_parent(tmp_path, name="m.db"):
    """A SQLite database at the previous head: the models' tables, taken back by the revision's downgrade."""
    md = _metadata()
    engine = sa.create_engine(f"sqlite:///{tmp_path / name}")
    md.create_all(engine)
    _run(engine, _load_migration().downgrade)
    return engine


def _sqlite_names(engine):
    insp = sa.inspect(engine)
    names = set(insp.get_table_names())
    for t in insp.get_table_names():
        names |= {c["name"] for c in insp.get_check_constraints(t) if c.get("name")}
        names |= {u["name"] for u in insp.get_unique_constraints(t) if u.get("name")}
        names |= {f["name"] for f in insp.get_foreign_keys(t) if f.get("name")}
        names |= {i["name"] for i in insp.get_indexes(t) if i.get("name")}
        names |= {f"{t}.{c['name']}" for c in insp.get_columns(t)}
    return names


@pytest.mark.unit
def test_upgrade_on_sqlite_reaches_the_models_and_keeps_every_row(tmp_path):
    engine = _sqlite_at_parent(tmp_path)
    try:
        before_names = _sqlite_names(engine)
        assert "collections" in before_names and "volumes" not in before_names
        assert {"records.collection_id", "collections.parent_collection_id", "collections.collection_type",
                "colour_card_sets_collection_id_number_key", "check_collection_testing_kept",
                "ix_collections_external_id"} <= before_names
        with engine.begin() as conn:
            for sql in ROWS:
                conn.execute(sa.text(sql))
        before = _fingerprint(engine, upgraded=False)
        assert {t: n for t, (n, _) in before.items()} == COUNTS

        _run(engine, _load_migration().upgrade)

        fresh = sa.create_engine("sqlite://")
        _metadata().create_all(fresh)
        assert _shape(engine) == _shape(fresh)
        assert not [n for n in _sqlite_names(engine) if "collection" in n]
        assert _fingerprint(engine, upgraded=True) == before
        assert _type_and_metadata(engine, upgraded=True) == {
            1: (None, None),
            2: (None, {"shelf": "A-3", "collection_type": "box"}),
            3: (None, {"collection_type": "legajo"}),
        }
        with engine.connect() as conn:
            # The foreign keys point at volumes: a record of a missing volume is refused.
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
            with pytest.raises(sa.exc.IntegrityError):
                conn.execute(sa.text("INSERT INTO records (title, status, capture_mode, created_at, volume_id)"
                                     f" VALUES ('x', 'captured', 'single', {TS}, 99)"))
            conn.rollback()
            conn.exec_driver_sql("PRAGMA foreign_keys=OFF")

        _run(engine, _load_migration().downgrade)
        assert _sqlite_names(engine) == before_names
        assert _fingerprint(engine, upgraded=False) == before
        # The folded values stay in archival_metadata; the column comes back empty.
        assert _type_and_metadata(engine, upgraded=False) == {
            1: (None, None),
            2: (None, {"shelf": "A-3", "collection_type": "box"}),
            3: (None, {"collection_type": "legajo"}),
        }

        _run(engine, _load_migration().upgrade)
        assert _shape(engine) == _shape(fresh)
        assert _fingerprint(engine, upgraded=True) == before
    finally:
        engine.dispose()


@pytest.mark.unit
@pytest.mark.parametrize("metadata, problem", [
    ("'[1, 2]'", "neither NULL nor a JSON object in volumes 2"),
    ("'\"text\"'", "neither NULL nor a JSON object in volumes 2"),
    ("'{\"collection_type\": \"fonds\"}'", 'already has a different "collection_type" in volumes 2'),
])
def test_upgrade_refuses_a_collection_type_it_cannot_keep(tmp_path, metadata, problem):
    engine = _sqlite_at_parent(tmp_path)
    try:
        with engine.begin() as conn:
            conn.execute(sa.text(ROWS[0]))
            conn.execute(sa.text("INSERT INTO collections (id, name, project_id, created_at, collection_type, "
                                 f"archival_metadata) VALUES (2, 'Tomo', 1, {TS}, 'box', {metadata})"))
            conn.execute(sa.text("INSERT INTO collections (id, name, project_id, created_at, collection_type, "
                                 f"archival_metadata) VALUES (3, 'Tomo 3', 1, {TS}, NULL, {metadata})"))
        with pytest.raises(RuntimeError) as raised:
            _run(engine, _load_migration().upgrade)
        assert problem in str(raised.value)
        # Volume 3 has no collection_type, so its metadata is not looked at.
        assert "3" not in str(raised.value).split("volumes ")[-1]
        assert "collections" in sa.inspect(engine).get_table_names()
        with engine.connect() as conn:
            assert conn.execute(sa.text("SELECT collection_type FROM collections WHERE id = 2")).scalar() == "box"
    finally:
        engine.dispose()


@pytest.mark.unit
def test_upgrade_folds_a_collection_type_whose_metadata_is_json_null(tmp_path):
    # 0.4.0's create handler passes archival_metadata=None to a JSON column,
    # which stores the JSON value null, not SQL NULL.
    engine = _sqlite_at_parent(tmp_path)
    try:
        with engine.begin() as conn:
            conn.execute(sa.text(ROWS[0]))
            for vid, ctype in ((2, "'box'"), (3, "NULL")):
                conn.execute(sa.text("INSERT INTO collections (id, name, project_id, created_at, collection_type, "
                                     f"archival_metadata) VALUES ({vid}, 'Tomo', 1, {TS}, {ctype}, 'null')"))
        _run(engine, _load_migration().upgrade)
        with engine.connect() as conn:
            rows = conn.execute(sa.text("SELECT id, archival_metadata FROM volumes ORDER BY id")).all()
        assert [(r[0], r[1]) for r in rows] == [(2, '{"collection_type": "box"}'), (3, "null")]
    finally:
        engine.dispose()


@pytest.mark.unit
def test_upgrade_accepts_metadata_that_already_holds_the_same_collection_type(tmp_path):
    engine = _sqlite_at_parent(tmp_path)
    try:
        with engine.begin() as conn:
            conn.execute(sa.text(ROWS[0]))
            conn.execute(sa.text("INSERT INTO collections (id, name, project_id, created_at, collection_type, "
                                 f"archival_metadata) VALUES (2, 'Tomo', 1, {TS}, 'box', "
                                 "'{\"collection_type\": \"box\", \"shelf\": \"A\"}')"))
        _run(engine, _load_migration().upgrade)
        assert _type_and_metadata(engine, upgraded=True)[2] == (None, {"collection_type": "box", "shelf": "A"})
    finally:
        engine.dispose()


@pytest.mark.unit
def test_downgrade_leaves_archival_metadata_as_it_is(tmp_path):
    engine = _sqlite_at_parent(tmp_path)
    try:
        _run(engine, _load_migration().upgrade)
        with engine.begin() as conn:
            conn.execute(sa.text(ROWS[0]))
            for vid, meta in ((1, '{"collection_type": "series", "shelf": "A"}'), (2, '{"collection_type": 7}')):
                conn.execute(sa.text("INSERT INTO volumes (id, name, project_id, created_at, archival_metadata) "
                                     f"VALUES ({vid}, 'Tomo', 1, {TS}, '{meta}')"))
        _run(engine, _load_migration().downgrade)
        assert _type_and_metadata(engine, upgraded=False) == {
            1: (None, {"collection_type": "series", "shelf": "A"}), 2: (None, {"collection_type": 7})}
    finally:
        engine.dispose()


# The volumes of a unit as they are: collection_type NULL everywhere, and
# archival_metadata SQL NULL, JSON null, or an object, one of them holding a
# "collection_type" key of its own.
UNTYPED_METADATA = ("NULL", "'null'", "'{\"shelf\": \"A-3\"}'", "'{\"collection_type\": \"series\", \"shelf\": \"A\"}'",
                    "'{ \"b\" : 1,\"a\" :[2, 3] }'")


def _insert_untyped_volumes(engine):
    with engine.begin() as conn:
        conn.execute(sa.text(ROWS[0]))
        for vid, meta in enumerate(UNTYPED_METADATA, start=1):
            conn.execute(sa.text("INSERT INTO collections (id, name, project_id, created_at, collection_type, "
                                 f"archival_metadata) VALUES ({vid}, 'Tomo {vid}', 1, {TS}, NULL, {meta})"))


def _collections_as_text(engine, metadata_text):
    """Every row of collections, each column by name as text, archival_metadata as stored."""
    with engine.connect() as conn:
        rows = conn.execute(sa.text(
            f"SELECT *, {metadata_text} AS metadata_text, archival_metadata IS NULL AS sql_null "
            "FROM collections ORDER BY id")).mappings().all()
    return [{k: (None if v is None else str(v)) for k, v in row.items() if k != "archival_metadata"} for row in rows]


@pytest.mark.unit
def test_a_round_trip_with_no_collection_type_keeps_every_volume_as_it_was_on_sqlite(tmp_path):
    engine = _sqlite_at_parent(tmp_path)
    try:
        _insert_untyped_volumes(engine)
        before = _collections_as_text(engine, "CAST(archival_metadata AS TEXT)")
        _run(engine, _load_migration().upgrade)
        _run(engine, _load_migration().downgrade)
        assert _collections_as_text(engine, "CAST(archival_metadata AS TEXT)") == before
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# PostgreSQL (opt-in)
# ---------------------------------------------------------------------------

@contextmanager
def _postgresql_schema():
    """An engine whose search_path is a new private schema, dropped afterwards; skips without a server."""
    if "DATABASE_HOST" not in os.environ:
        pytest.skip("opt-in: set DATABASE_* to a PostgreSQL server")
    from sqlalchemy.exc import OperationalError

    from app.core.db import DATABASE_URL

    schema = f"captua_migtest_{uuid.uuid4().hex[:12]}"
    admin = sa.create_engine(DATABASE_URL)
    try:
        with admin.begin() as conn:
            conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
    except OperationalError as exc:
        admin.dispose()
        pytest.skip(f"DATABASE_* does not reach a PostgreSQL server: {exc.orig}")
    engine = sa.create_engine(DATABASE_URL, connect_args={"options": f"-csearch_path={schema}"})
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(sa.text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def _released_migrations_to(engine, target):
    """Run every revision from the base to `target`, in order, as `alembic upgrade` does."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    script = ScriptDirectory.from_config(Config(str(BACKEND_ROOT / "alembic.ini")))
    revisions = list(reversed(list(script.iterate_revisions(target, "base"))))
    for revision in revisions:
        _run(engine, revision.module.upgrade)


def _pg_names(engine):
    """Every relation, constraint and column name in the schema, and its sequence's last value."""
    with engine.connect() as conn:
        rel = {r[0] for r in conn.execute(sa.text(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = current_schema()"))}
        con = {r[0] for r in conn.execute(sa.text(
            "SELECT conname FROM pg_constraint con JOIN pg_namespace n ON n.oid = con.connamespace "
            "WHERE n.nspname = current_schema()"))}
        col = {f"{r[0]}.{r[1]}" for r in conn.execute(sa.text(
            "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = current_schema()"))}
    return rel | con | col


def _pg_definitions(engine, tables):
    """(table, constraint or index name, definition) for `tables`, to compare a migrated schema with a fresh one."""
    with engine.connect() as conn:
        cons = {(r[0], r[1], r[2]) for r in conn.execute(sa.text(
            "SELECT t.relname, con.conname, pg_get_constraintdef(con.oid) FROM pg_constraint con "
            "JOIN pg_class t ON t.oid = con.conrelid JOIN pg_namespace n ON n.oid = con.connamespace "
            "WHERE n.nspname = current_schema() AND t.relname = ANY(:t)"), {"t": list(tables)})}
        idx = {(r[0], r[1], r[2].split(" USING ", 1)[1]) for r in conn.execute(sa.text(
            "SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema() "
            "AND tablename = ANY(:t)"), {"t": list(tables)})}
    return cons | idx


@pytest.mark.unit
def test_upgrade_downgrade_and_upgrade_on_postgresql_keep_every_row():
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    mod = _load_migration()
    with _postgresql_schema() as engine:
        _released_migrations_to(engine, PARENT)
        with engine.connect() as conn:
            assert mod._found(conn, "collection") == mod._expected(upgraded=False)
        before_names = _pg_names(engine)
        with engine.begin() as conn:
            for sql in ROWS:
                conn.execute(sa.text(sql))
            conn.execute(sa.text("SELECT setval('collections_id_seq', 3)"))
        before = _fingerprint(engine, upgraded=False)
        assert {t: n for t, (n, _) in before.items()} == COUNTS

        _run(engine, mod.upgrade)

        names = _pg_names(engine)
        assert NEW_NAMES <= names
        assert not [n for n in names if "collection" in n]
        assert {"volumes.parent_volume_id", "records.volume_id", "fisqua_status.volume_id"} <= names
        assert "volumes.collection_type" not in names
        assert _fingerprint(engine, upgraded=True) == before
        assert _type_and_metadata(engine, upgraded=True) == {
            1: (None, None),
            2: (None, {"shelf": "A-3", "collection_type": "box"}),
            3: (None, {"collection_type": "legajo"}),
        }
        with engine.connect() as conn:
            # The drift guard (alembic check) finds nothing.
            assert _without_later_columns(compare_metadata(MigrationContext.configure(conn), _metadata())) == []
            assert conn.execute(sa.text("SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                                        "WHERE conname = 'check_volume_parent'")).scalar().count("parent_volume_id") == 2
        with engine.begin() as conn:
            # The id default follows the renamed sequence.
            new_id = conn.execute(sa.text(
                f"INSERT INTO volumes (name, project_id, created_at) VALUES ('Tomo 4', 1, {TS}) RETURNING id")).scalar()
            assert new_id == 4
            conn.execute(sa.text("DELETE FROM volumes WHERE id = 4"))

        _run(engine, mod.downgrade)
        assert _pg_names(engine) == before_names
        assert _fingerprint(engine, upgraded=False) == before
        # The folded values stay in archival_metadata; the column comes back empty.
        assert _type_and_metadata(engine, upgraded=False) == {
            1: (None, None),
            2: (None, {"shelf": "A-3", "collection_type": "box"}),
            3: (None, {"collection_type": "legajo"}),
        }

        _run(engine, mod.upgrade)
        assert _pg_names(engine) == names
        assert _fingerprint(engine, upgraded=True) == before


@pytest.mark.unit
def test_a_fresh_install_on_postgresql_has_the_names_of_a_migrated_unit():
    mod = _load_migration()
    tables = ("volumes",) + mod.REFERENCING_TABLES
    with _postgresql_schema() as migrated, _postgresql_schema() as fresh:
        _released_migrations_to(migrated, PARENT)
        _run(migrated, mod.upgrade)
        _metadata().create_all(fresh)
        a, b = _pg_definitions(migrated, tables), _pg_definitions(fresh, tables)
        about_volumes = lambda items: {i for i in items if "volume" in i[1]}  # noqa: E731
        assert about_volumes(a) == about_volumes(b)
        assert {n for _, n, _ in about_volumes(a)} | {"volumes", "volumes_id_seq"} == NEW_NAMES


@pytest.mark.unit
def test_the_preflight_on_postgresql_refuses_an_unexpected_object_and_changes_nothing():
    mod = _load_migration()
    with _postgresql_schema() as engine:
        _released_migrations_to(engine, PARENT)
        with engine.begin() as conn:
            conn.execute(sa.text("CREATE INDEX ix_collections_sequence ON collections (sequence)"))
            conn.execute(sa.text("ALTER TABLE records RENAME CONSTRAINT records_collection_id_fkey TO records_vol_fkey"))
        before = _pg_names(engine)
        with pytest.raises(RuntimeError) as raised:
            _run(engine, mod.upgrade)
        message = str(raised.value)
        assert "unexpected relation ('ix_collections_sequence', 'i')" in message
        assert "unexpected index ('collections', 'ix_collections_sequence')" in message
        assert "missing constraint ('records', 'records_collection_id_fkey', 'f')" in message
        assert _pg_names(engine) == before


@pytest.mark.unit
def test_the_fold_on_postgresql_refuses_metadata_that_is_not_an_object():
    mod = _load_migration()
    with _postgresql_schema() as engine:
        _released_migrations_to(engine, PARENT)
        with engine.begin() as conn:
            conn.execute(sa.text(ROWS[0]))
            conn.execute(sa.text("INSERT INTO collections (id, name, project_id, created_at, collection_type, "
                                 f"archival_metadata) VALUES (5, 'Tomo', 1, {TS}, 'box', '[1]')"))
        before = _pg_names(engine)
        with pytest.raises(RuntimeError, match="neither NULL nor a JSON object in volumes 5"):
            _run(engine, mod.upgrade)
        assert _pg_names(engine) == before



@pytest.mark.unit
def test_the_fold_on_postgresql_keeps_a_collection_type_whose_metadata_is_json_null():
    mod = _load_migration()
    with _postgresql_schema() as engine:
        _released_migrations_to(engine, PARENT)
        with engine.begin() as conn:
            conn.execute(sa.text(ROWS[0]))
            for vid, ctype in ((5, "'box'"), (6, "NULL")):
                conn.execute(sa.text("INSERT INTO collections (id, name, project_id, created_at, collection_type, "
                                     f"archival_metadata) VALUES ({vid}, 'Tomo', 1, {TS}, {ctype}, 'null')"))
            assert conn.execute(sa.text(
                "SELECT count(*) FROM collections WHERE archival_metadata IS NULL")).scalar() == 0
        _run(engine, mod.upgrade)
        with engine.connect() as conn:
            rows = conn.execute(sa.text(
                "SELECT id, archival_metadata::text, archival_metadata IS NULL FROM volumes ORDER BY id")).all()
        assert [tuple(r) for r in rows] == [(5, '{"collection_type": "box"}', False), (6, "null", False)]


@pytest.mark.unit
def test_a_round_trip_with_no_collection_type_keeps_every_volume_as_it_was_on_postgresql():
    mod = _load_migration()
    with _postgresql_schema() as engine:
        _released_migrations_to(engine, PARENT)
        _insert_untyped_volumes(engine)
        before = _collections_as_text(engine, "archival_metadata::text")
        _run(engine, mod.upgrade)
        _run(engine, mod.downgrade)
        assert _collections_as_text(engine, "archival_metadata::text") == before

def _frontend_constant(file, name):
    return re.search(rf"const {name} = '([^']+)'", (FRONTEND_LIB / file).read_text()).group(1)


@pytest.mark.unit
def test_a_duplicate_stem_on_postgresql_is_refused_under_the_name_the_frontend_maps():
    from sqlalchemy.exc import IntegrityError

    from app.core import db_errors
    from app.models.volume import Volume

    mod = _load_migration()
    frontend_errors = (FRONTEND_LIB / "volume-errors.ts").read_text()
    with _postgresql_schema() as engine:
        _released_migrations_to(engine, PARENT)
        _run(engine, mod.upgrade)
        volumes = Volume.__table__
        with engine.begin() as conn:
            conn.execute(sa.text(ROWS[0]))
            conn.execute(volumes.insert().values(name="Tomo 1", project_id=1, filename_stem="co-a-1",
                                                 external_id="co-a-1"))

        def refused(**values):
            with pytest.raises(IntegrityError) as raised:
                with engine.begin() as conn:
                    conn.execute(volumes.insert().values(name="Tomo", project_id=1, **values))
            return db_errors.constraint_name(raised.value)

        stem = refused(filename_stem="co-a-1")
        assert stem == "volumes_filename_stem_key" == _frontend_constant("volume-stem.ts", "STEM_UNIQUE_CONSTRAINT")
        assert refused(external_id="co-a-1") == "ix_volumes_external_id"
        for name, values in (("check_volume_filename_stem_pattern", {"filename_stem": "No Slug"}),
                             ("check_volume_filename_stem_length", {"filename_stem": "a" * 28}),
                             ("check_volume_date_range", {"date_start": "2020-02-01", "date_end": "2020-01-01"})):
            assert refused(**values) == name
            assert f"'{name}'" in frontend_errors
        for name in (stem, "ix_volumes_external_id"):
            assert name in db_errors._CONSTRAINT_MESSAGES
