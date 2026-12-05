"""rename collections to volumes in the database, and drop collection_type (NEH-160)

Revision ID: 600735f4205d
Revises: ece9d464c1db
Create Date: 2026-12-05 19:00:00.000000

What the code calls a collection is the documentary unit the interface
calls a volume. This revision renames it in the database: the table
`collections` becomes `volumes`, and every column, constraint, index and
sequence named after it is renamed the same way (`collection` to `volume`,
`collections` to `volumes`). A fresh install, whose tables are made from the
models, ends with the same names.

On PostgreSQL, in order:

1. Preflight. Every relation, constraint, index and column in the current
   schema whose name contains `collection` is listed and compared with
   EXPECTED_RELATIONS, EXPECTED_INDEXES, EXPECTED_CONSTRAINTS and
   EXPECTED_COLUMNS: the objects the released migrations create. If the two
   differ, the upgrade stops with the difference and changes nothing.
2. `collections.collection_type` is dropped. Each non-NULL value is first
   kept under the key "collection_type" of the row's `archival_metadata`,
   when that is NULL or a JSON object without that key; any other row stops
   the upgrade with its id.
3. The renames, in this order: the table, its sequence, its primary key and
   unique constraint, its three indexes, `parent_collection_id` and the two
   foreign keys of the table, the seven CHECKs; then, in each of the six
   tables that refer to the volume, `collection_id` to `volume_id`, its
   foreign key, its index, and the unique constraint of `colour_card_sets`.
   PostgreSQL rewrites every definition that uses a renamed column (the
   CHECKs, the indexes, `check_record_single_parent` on records) and the
   identity default of `volumes.id`.
4. Postcondition: no relation, constraint, index or column in the current
   schema is named after a collection, and no constraint, index or column
   default refers to one; otherwise the upgrade stops.

The migration runs in one transaction, so a refusal at any step leaves the
database as it was. No stored value is rewritten other than the folded
`archival_metadata` of rows with a `collection_type`: the system log's
actions and detail text, the Fisqua outbox's manifests and the volumes'
custom attributes keep the word collection where they hold it.

On SQLite, where the tests run, the same end state is reached with
rename_table and batch_alter_table: each table is rebuilt with its
columns renamed and its constraints and indexes given the new names.
SQLite has no preflight.

Downgrade reverses every rename, adds `collection_type VARCHAR(50) NULL`
back, and moves a string "collection_type" key of `archival_metadata`
of at most 50 characters back into it; the object left with no key
becomes NULL. On PostgreSQL the downgrade checks the renamed objects
first and the restored ones last, as the upgrade does.

Version: 0.5.0
"""
import re
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '600735f4205d'
down_revision: Union[str, None] = 'ece9d464c1db'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


OLD_TABLE = 'collections'
NEW_TABLE = 'volumes'
TYPE_COLUMN = 'collection_type'
TYPE_COLUMN_LENGTH = 50
# The key of archival_metadata that keeps a collection_type value.
TYPE_KEY = 'collection_type'
COLUMN_RENAMES = (('parent_collection_id', 'parent_volume_id'), ('collection_id', 'volume_id'))

# The six tables whose collection_id refers to the volume.
REFERENCING_TABLES = (
    'records', 'record_status_changes', 'fisqua_outbox', 'fisqua_status', 'colour_card_sets', 'capture_requests')

# What the released migrations leave in the schema under a name containing
# `collection`, on PostgreSQL. Unnamed constraints carry PostgreSQL's
# default names (<table>_<column>_fkey, <table>_pkey, <table>_<column>_key).
EXPECTED_RELATIONS = {
    # pg_class.relname: relkind (r table, S sequence, i index)
    'collections': 'r',
    'collections_id_seq': 'S',
    'collections_pkey': 'i',
    'collections_filename_stem_key': 'i',
    'ix_collections_id': 'i',
    'ix_collections_name': 'i',
    'ix_collections_external_id': 'i',
    'ix_records_collection_id': 'i',
    'ix_record_status_changes_collection_id': 'i',
    'ix_fisqua_outbox_collection_id': 'i',
    'ix_colour_card_sets_collection_id': 'i',
    'colour_card_sets_collection_id_number_key': 'i',
}
EXPECTED_INDEXES = {
    # pg_indexes: (tablename, indexname)
    ('collections', 'collections_pkey'),
    ('collections', 'collections_filename_stem_key'),
    ('collections', 'ix_collections_id'),
    ('collections', 'ix_collections_name'),
    ('collections', 'ix_collections_external_id'),
    ('records', 'ix_records_collection_id'),
    ('record_status_changes', 'ix_record_status_changes_collection_id'),
    ('fisqua_outbox', 'ix_fisqua_outbox_collection_id'),
    ('colour_card_sets', 'ix_colour_card_sets_collection_id'),
    ('colour_card_sets', 'colour_card_sets_collection_id_number_key'),
}
EXPECTED_CONSTRAINTS = {
    # pg_constraint: (table, conname, contype) (p primary key, u unique, f foreign key, c check)
    ('collections', 'collections_pkey', 'p'),
    ('collections', 'collections_filename_stem_key', 'u'),
    ('collections', 'collections_parent_collection_id_fkey', 'f'),
    ('collections', 'collections_project_id_fkey', 'f'),
    ('collections', 'check_collection_parent', 'c'),
    ('collections', 'check_collection_date_range', 'c'),
    ('collections', 'check_collection_capture_counter', 'c'),
    ('collections', 'check_collection_filename_stem_length', 'c'),
    ('collections', 'check_collection_filename_stem_pattern', 'c'),
    ('collections', 'check_collection_external_id_trimmed', 'c'),
    ('collections', 'check_collection_testing_kept', 'c'),
    ('records', 'records_collection_id_fkey', 'f'),
    ('record_status_changes', 'record_status_changes_collection_id_fkey', 'f'),
    ('fisqua_outbox', 'fisqua_outbox_collection_id_fkey', 'f'),
    ('fisqua_status', 'fisqua_status_collection_id_fkey', 'f'),
    ('colour_card_sets', 'colour_card_sets_collection_id_fkey', 'f'),
    ('colour_card_sets', 'colour_card_sets_collection_id_number_key', 'u'),
    ('capture_requests', 'capture_requests_collection_id_fkey', 'f'),
}
EXPECTED_COLUMNS = {
    # information_schema.columns: (table_name, column_name)
    ('collections', 'collection_type'),
    ('collections', 'parent_collection_id'),
    ('records', 'collection_id'),
    ('record_status_changes', 'collection_id'),
    ('fisqua_outbox', 'collection_id'),
    ('fisqua_status', 'collection_id'),
    ('colour_card_sets', 'collection_id'),
    ('capture_requests', 'collection_id'),
}


def renamed(name: str) -> str:
    """The new name of an object named after a collection: `collections` to `volumes`, `collection` to `volume`."""
    return name.replace('collections', 'volumes').replace('collection', 'volume')


def restored(name: str) -> str:
    """The old name of an object renamed by `renamed`."""
    return name.replace('volumes', 'collections').replace('volume', 'collection')


def _expected(upgraded: bool) -> dict:
    """The expected objects before the upgrade, or after it when `upgraded`, in the shape `_found` returns."""
    columns = EXPECTED_COLUMNS
    if upgraded:
        columns = {(t, c) for t, c in columns if c != TYPE_COLUMN}
    sets = {
        'relations': set(EXPECTED_RELATIONS.items()),
        'indexes': EXPECTED_INDEXES,
        'constraints': EXPECTED_CONSTRAINTS,
        'columns': columns,
    }
    if not upgraded:
        return {k: set(v) for k, v in sets.items()}
    return {k: {tuple(renamed(part) if i < 2 else part for i, part in enumerate(item)) for item in v}
            for k, v in sets.items()}


def _found(conn, word: str) -> dict:
    """Every relation, index, constraint and column in current_schema() whose name contains `word`."""
    pattern = f'%{word}%'
    relations = conn.execute(sa.text(
        "SELECT c.relname, c.relkind::text FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = current_schema() AND c.relname ILIKE :p"), {'p': pattern}).all()
    indexes = conn.execute(sa.text(
        "SELECT tablename, indexname FROM pg_indexes "
        "WHERE schemaname = current_schema() AND (indexname ILIKE :p OR tablename ILIKE :p)"),
        {'p': pattern}).all()
    constraints = conn.execute(sa.text(
        "SELECT t.relname, con.conname, con.contype::text FROM pg_constraint con "
        "JOIN pg_class t ON t.oid = con.conrelid JOIN pg_namespace n ON n.oid = con.connamespace "
        "WHERE n.nspname = current_schema() AND (con.conname ILIKE :p OR t.relname ILIKE :p)"),
        {'p': pattern}).all()
    columns = conn.execute(sa.text(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND column_name ILIKE :p"), {'p': pattern}).all()
    return {
        'relations': {tuple(r) for r in relations},
        'indexes': {tuple(r) for r in indexes},
        'constraints': {tuple(r) for r in constraints},
        'columns': {tuple(r) for r in columns},
    }


KINDS = {'relations': 'relation', 'indexes': 'index', 'constraints': 'constraint', 'columns': 'column'}


def _difference(found: dict, expected: dict) -> list:
    lines = []
    for kind, label in KINDS.items():
        for item in sorted(found[kind] - expected[kind]):
            lines.append(f"unexpected {label} {item}")
        for item in sorted(expected[kind] - found[kind]):
            lines.append(f"missing {label} {item}")
    return lines


def _check_postgresql(conn, word: str, expected: dict, when: str) -> None:
    difference = _difference(_found(conn, word), expected)
    if difference:
        raise RuntimeError(
            f"Cannot {when}: the database's objects named after a {word} are not the ones this revision "
            f"expects, so it changes nothing. Differences: " + "; ".join(difference))


# What a constraint or index definition or a column default must not
# mention after each direction: the names it renames from. A stored value in
# a definition (the CHECK on records.closed_reason allows
# 'leaf_missing_from_volume') is not a name, so after a downgrade only the
# renamed identifiers are looked for.
LEFT_AFTER_UPGRADE = ('%collection%',)
LEFT_AFTER_DOWNGRADE = ('%volumes%', '%volume_id%')


def _references_left(conn, patterns) -> list:
    """Constraint and index definitions and column defaults in current_schema() that match one of `patterns`."""
    left = []
    for pattern in patterns:
        left += [f"constraint {r[0]}: {r[1]}" for r in conn.execute(sa.text(
            "SELECT con.conname, pg_get_constraintdef(con.oid) FROM pg_constraint con "
            "JOIN pg_namespace n ON n.oid = con.connamespace "
            "WHERE n.nspname = current_schema() AND pg_get_constraintdef(con.oid) ILIKE :p"), {'p': pattern})]
        left += [f"index {r[0]}: {r[1]}" for r in conn.execute(sa.text(
            "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema() AND indexdef ILIKE :p"),
            {'p': pattern})]
        left += [f"default of {r[0]}.{r[1]}: {r[2]}" for r in conn.execute(sa.text(
            "SELECT table_name, column_name, column_default FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND column_default ILIKE :p"), {'p': pattern})]
    return left


def _postcondition_postgresql(conn, word: str, patterns, when: str) -> None:
    found = _found(conn, word)
    left = [f"{KINDS[kind]} {item}" for kind in KINDS for item in sorted(found[kind])]
    left += _references_left(conn, patterns)
    if left:
        raise RuntimeError(f"Cannot {when}: these objects still name a {word}: " + "; ".join(left))


def _rename_steps() -> list:
    """The upgrade's renames in order, as (kind, table as named after the upgrade, old name)."""
    steps = [('table', None, OLD_TABLE), ('sequence', None, 'collections_id_seq'),
             ('constraint', NEW_TABLE, 'collections_pkey'),
             ('constraint', NEW_TABLE, 'collections_filename_stem_key'),
             ('index', None, 'ix_collections_id'), ('index', None, 'ix_collections_name'),
             ('index', None, 'ix_collections_external_id'),
             ('column', NEW_TABLE, 'parent_collection_id'),
             ('constraint', NEW_TABLE, 'collections_parent_collection_id_fkey'),
             ('constraint', NEW_TABLE, 'collections_project_id_fkey')]
    steps += [('constraint', NEW_TABLE, name)
              for table, name, kind in sorted(EXPECTED_CONSTRAINTS) if kind == 'c']
    for table in REFERENCING_TABLES:
        steps.append(('column', table, 'collection_id'))
        steps.append(('constraint', table, f'{table}_collection_id_fkey'))
        if (table, f'ix_{table}_collection_id') in EXPECTED_INDEXES:
            steps.append(('index', None, f'ix_{table}_collection_id'))
        if (table, f'{table}_collection_id_number_key', 'u') in EXPECTED_CONSTRAINTS:
            steps.append(('constraint', table, f'{table}_collection_id_number_key'))
    return steps


def _rename_statement(kind, table, source, target) -> str:
    if kind == 'table':
        return f'ALTER TABLE "{source}" RENAME TO "{target}"'
    if kind == 'sequence':
        return f'ALTER SEQUENCE "{source}" RENAME TO "{target}"'
    if kind == 'index':
        return f'ALTER INDEX "{source}" RENAME TO "{target}"'
    if kind == 'column':
        return f'ALTER TABLE "{table}" RENAME COLUMN "{source}" TO "{target}"'
    return f'ALTER TABLE "{table}" RENAME CONSTRAINT "{source}" TO "{target}"'


def _metadata_table(table: str):
    return sa.table(table, sa.column('id', sa.Integer), sa.column(TYPE_COLUMN, sa.String),
                    sa.column('archival_metadata', sa.JSON))


def _fold_collection_type(conn) -> None:
    """Keep each non-NULL collection_type under archival_metadata's TYPE_KEY, or refuse."""
    t = _metadata_table(OLD_TABLE)
    rows = conn.execute(
        sa.select(t.c.id, t.c[TYPE_COLUMN], t.c.archival_metadata,
                  t.c.archival_metadata.is_(None).label('sql_null'))
        .where(t.c[TYPE_COLUMN].isnot(None)).order_by(t.c.id)).all()
    if not rows:
        return
    not_objects = [r.id for r in rows if not r.sql_null and not isinstance(r.archival_metadata, dict)]
    holding_key = [r.id for r in rows if isinstance(r.archival_metadata, dict) and TYPE_KEY in r.archival_metadata]
    if not_objects or holding_key:
        problems = []
        if not_objects:
            problems.append("archival_metadata is neither NULL nor a JSON object in volumes "
                            + ", ".join(map(str, not_objects)))
        if holding_key:
            problems.append(f'archival_metadata already has a "{TYPE_KEY}" key in volumes '
                            + ", ".join(map(str, holding_key)))
        raise RuntimeError(
            f"Cannot upgrade: collection_type is to be kept in archival_metadata before it is dropped, "
            f"but {'; and '.join(problems)}. Correct those rows, then upgrade.")
    for r in rows:
        metadata = dict(r.archival_metadata or {})
        metadata[TYPE_KEY] = r[1]
        conn.execute(t.update().where(t.c.id == r.id).values(archival_metadata=metadata))


def _unfold_collection_type(conn) -> None:
    """Move a string TYPE_KEY of archival_metadata, of at most TYPE_COLUMN_LENGTH characters, back into collection_type."""
    t = _metadata_table(OLD_TABLE)
    rows = conn.execute(sa.select(t.c.id, t.c.archival_metadata)
                        .where(t.c.archival_metadata.isnot(None)).order_by(t.c.id)).all()
    for r in rows:
        metadata = r.archival_metadata
        if not isinstance(metadata, dict):
            continue
        value = metadata.get(TYPE_KEY)
        if not isinstance(value, str) or len(value) > TYPE_COLUMN_LENGTH:
            continue
        rest = {k: v for k, v in metadata.items() if k != TYPE_KEY}
        conn.execute(t.update().where(t.c.id == r.id).values(
            **{TYPE_COLUMN: value, 'archival_metadata': rest if rest else sa.null()}))


def _upgrade_postgresql(conn) -> None:
    _check_postgresql(conn, 'collection', _expected(upgraded=False), 'upgrade')
    _fold_collection_type(conn)
    op.execute(f'ALTER TABLE "{OLD_TABLE}" DROP COLUMN "{TYPE_COLUMN}"')
    for kind, table, name in _rename_steps():
        op.execute(_rename_statement(kind, table, name, renamed(name)))
    _postcondition_postgresql(conn, 'collection', LEFT_AFTER_UPGRADE, 'upgrade')
    _check_postgresql(conn, 'volume', _expected(upgraded=True), 'upgrade')


def _downgrade_postgresql(conn) -> None:
    _check_postgresql(conn, 'volume', _expected(upgraded=True), 'downgrade')
    for kind, table, name in reversed(_rename_steps()):
        op.execute(_rename_statement(kind, table, renamed(name), name))
    op.execute(f'ALTER TABLE "{OLD_TABLE}" ADD COLUMN "{TYPE_COLUMN}" VARCHAR({TYPE_COLUMN_LENGTH}) NULL')
    _unfold_collection_type(conn)
    _postcondition_postgresql(conn, 'volume', LEFT_AFTER_DOWNGRADE, 'downgrade')
    _check_postgresql(conn, 'collection', _expected(upgraded=False), 'downgrade')


def _substitute_columns(sqltext: str, columns: dict) -> str:
    for source, target in columns.items():
        sqltext = re.sub(rf'\b{source}\b', target, sqltext)
    return sqltext


def _rebuild_sqlite(table: str, columns: dict, name_map, drop=(), add=()) -> None:
    """Rebuild one SQLite table with `columns` renamed ({old: new}) and every
    named constraint or index that `name_map` renames given its new name.

    A CHECK that uses a renamed column is written again with the new column
    name, since the rebuild copies a reflected CHECK's text as it is.
    """
    insp = sa.inspect(op.get_bind())
    checks = [c for c in insp.get_check_constraints(table) if c.get('name')]
    uniques = [u for u in insp.get_unique_constraints(table) if u.get('name')]
    fks = [f for f in insp.get_foreign_keys(table) if f.get('name')]
    indexes = [i for i in insp.get_indexes(table) if i.get('name')]
    with op.batch_alter_table(table, recreate='always') as batch:
        for column in drop:
            batch.drop_column(column)
        for source, target in columns.items():
            batch.alter_column(source, new_column_name=target)
        for check in checks:
            name, sqltext = check['name'], check['sqltext']
            new_text = _substitute_columns(sqltext, columns)
            if name_map(name) != name or new_text != sqltext:
                batch.drop_constraint(name, type_='check')
                batch.create_check_constraint(name_map(name), new_text)
        # Inside the batch a renamed column is still found by its old name.
        for unique in uniques:
            if name_map(unique['name']) != unique['name']:
                batch.drop_constraint(unique['name'], type_='unique')
                batch.create_unique_constraint(name_map(unique['name']), unique['column_names'])
        for fk in fks:
            if name_map(fk['name']) != fk['name']:
                batch.drop_constraint(fk['name'], type_='foreignkey')
                batch.create_foreign_key(
                    name_map(fk['name']), fk['referred_table'], fk['constrained_columns'], fk['referred_columns'],
                    **{k: v for k, v in (fk.get('options') or {}).items() if k in ('ondelete', 'onupdate')})
        for column in add:
            batch.add_column(column)
    # The rebuild keeps each index on its renamed column, under its old name.
    for index in indexes:
        if name_map(index['name']) != index['name']:
            op.drop_index(index['name'], table_name=table)
            op.create_index(name_map(index['name']), table, [columns.get(c, c) for c in index['column_names']],
                            unique=bool(index['unique']))


def _upgrade_sqlite(conn) -> None:
    _fold_collection_type(conn)
    op.rename_table(OLD_TABLE, NEW_TABLE)
    _rebuild_sqlite(NEW_TABLE, {'parent_collection_id': 'parent_volume_id'}, renamed, drop=(TYPE_COLUMN,))
    for table in REFERENCING_TABLES:
        _rebuild_sqlite(table, {'collection_id': 'volume_id'}, renamed)


def _downgrade_sqlite(conn) -> None:
    for table in reversed(REFERENCING_TABLES):
        _rebuild_sqlite(table, {'volume_id': 'collection_id'}, restored)
    _rebuild_sqlite(NEW_TABLE, {'parent_volume_id': 'parent_collection_id'}, restored,
                    add=(sa.Column(TYPE_COLUMN, sa.String(TYPE_COLUMN_LENGTH), nullable=True),))
    op.rename_table(NEW_TABLE, OLD_TABLE)
    _unfold_collection_type(conn)


def upgrade() -> None:
    conn = op.get_bind()
    if conn.dialect.name == 'postgresql':
        _upgrade_postgresql(conn)
    else:
        _upgrade_sqlite(conn)


def downgrade() -> None:
    conn = op.get_bind()
    if conn.dialect.name == 'postgresql':
        _downgrade_postgresql(conn)
    else:
        _downgrade_sqlite(conn)
