"""add quick scan: the users' switch, the quick-scan-only role value, and the sessions and their pictures

Revision ID: a9c3e5f7b2d4
Revises: f8b2d4e6a0c1
Create Date: 2026-12-04 18:00:00.000000

Quick scan takes JPEG pictures with the unit's cameras outside every
project and volume (app.core.quick_scan, app.models.quick_scan).

- `users.quick_scan` (Boolean, NOT NULL, server default false): whether an
  administrator or an operator may take quick-scan pictures. Every existing
  account is left without it.
- `check_user_role` gains `quick_scan`, the role of a quick-scan-only
  account. The schema changes once for the whole feature; no route gives
  the role yet.
- `quick_scan_sessions`: id (String(32), the folder's name), owner_id
  (FK users ON DELETE SET NULL, nullable), owner_username, root,
  started_at, last_activity_at, finished_at, hold_activity_at, downloaded_at, next_seq
  and next_capture_no (each default 1), revision (default 0) and state (`open` or `removing`,
  `check_quick_scan_session_state`), with at most one open session per
  owner (`uq_quick_scan_one_open_per_owner`, a partial unique index).
- `quick_scan_images`: session_id (FK, ON DELETE CASCADE), seq, capture_no,
  side (`left` or `right`), filename, thumbnail, size, sha256,
  client_capture_id and created_at; seq unique in its session, and
  (session_id, client_capture_id, side) unique.

Downgrade refuses while any session exists, since its files would be left
under the projects root with nothing naming them, or while any account has
the quick_scan role, which the earlier role check does not allow.
Otherwise it drops the two tables and the column and narrows the check.

Written with batch_alter_table so it also runs on SQLite.

Version: 0.5.0
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a9c3e5f7b2d4'
down_revision: Union[str, None] = 'f8b2d4e6a0c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_ROLE_CHECK = "role IN ('admin','operator','reviewer','testing')"
NEW_ROLE_CHECK = "role IN ('admin','operator','reviewer','testing','quick_scan')"
STATE_CHECK = "state IN ('open', 'removing')"
SIDE_CHECK = "side IN ('left', 'right')"
ONE_OPEN_INDEX = 'uq_quick_scan_one_open_per_owner'
ONE_OPEN_WHERE = "state = 'open' AND owner_id IS NOT NULL"


def upgrade() -> None:
    with op.batch_alter_table('users') as batch:
        batch.add_column(sa.Column('quick_scan', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch.drop_constraint('check_user_role', type_='check')
        batch.create_check_constraint('check_user_role', NEW_ROLE_CHECK)

    op.create_table(
        'quick_scan_sessions',
        sa.Column('id', sa.String(32), primary_key=True),
        sa.Column('owner_id', sa.Integer(),
                  sa.ForeignKey('users.id', ondelete='SET NULL', name='quick_scan_sessions_owner_id_fkey'),
                  nullable=True),
        sa.Column('owner_username', sa.String(150), nullable=False),
        sa.Column('root', sa.String(1024), nullable=False),
        sa.Column('started_at', sa.DateTime(), nullable=False),
        sa.Column('last_activity_at', sa.DateTime(), nullable=False),
        sa.Column('finished_at', sa.DateTime(), nullable=True),
        sa.Column('hold_activity_at', sa.DateTime(), nullable=True),
        sa.Column('downloaded_at', sa.DateTime(), nullable=True),
        sa.Column('next_seq', sa.Integer(), server_default=sa.text('1'), nullable=False),
        sa.Column('next_capture_no', sa.Integer(), server_default=sa.text('1'), nullable=False),
        sa.Column('revision', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.Column('state', sa.String(16), server_default=sa.text("'open'"), nullable=False),
        sa.CheckConstraint(STATE_CHECK, name='check_quick_scan_session_state'),
    )
    op.create_index(ONE_OPEN_INDEX, 'quick_scan_sessions', ['owner_id'], unique=True,
                    postgresql_where=sa.text(ONE_OPEN_WHERE), sqlite_where=sa.text(ONE_OPEN_WHERE))

    op.create_table(
        'quick_scan_images',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('session_id', sa.String(32),
                  sa.ForeignKey('quick_scan_sessions.id', ondelete='CASCADE',
                                name='quick_scan_images_session_id_fkey'),
                  nullable=False),
        sa.Column('seq', sa.Integer(), nullable=False),
        sa.Column('capture_no', sa.Integer(), nullable=False),
        sa.Column('side', sa.String(8), nullable=False),
        sa.Column('filename', sa.String(32), nullable=False),
        sa.Column('thumbnail', sa.String(32), nullable=True),
        sa.Column('size', sa.BigInteger(), nullable=False),
        sa.Column('sha256', sa.String(64), nullable=False),
        sa.Column('client_capture_id', sa.String(64), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('session_id', 'seq', name='uq_quick_scan_images_session_seq'),
        sa.UniqueConstraint('session_id', 'client_capture_id', 'side', name='uq_quick_scan_images_client_capture'),
        sa.CheckConstraint(SIDE_CHECK, name='check_quick_scan_image_side'),
    )
    op.create_index('ix_quick_scan_images_session_id', 'quick_scan_images', ['session_id'])


def downgrade() -> None:
    conn = op.get_bind()
    sessions = conn.execute(sa.text("SELECT count(*) FROM quick_scan_sessions")).scalar()
    accounts = conn.execute(sa.text("SELECT count(*) FROM users WHERE role = 'quick_scan'")).scalar()
    if sessions or accounts:
        raise RuntimeError(
            f"Cannot downgrade: {sessions} quick scan session(s) and {accounts} account(s) with the "
            "quick_scan role exist. The earlier revision has no table for the sessions, so their files "
            "would be left on the unit with nothing naming them, and allows no quick_scan role. Collect "
            "or remove the sessions and change or delete the accounts first, or stay on this revision."
        )
    op.drop_index('ix_quick_scan_images_session_id', table_name='quick_scan_images')
    op.drop_table('quick_scan_images')
    op.drop_index(ONE_OPEN_INDEX, table_name='quick_scan_sessions')
    op.drop_table('quick_scan_sessions')
    with op.batch_alter_table('users') as batch:
        batch.drop_constraint('check_user_role', type_='check')
        batch.create_check_constraint('check_user_role', OLD_ROLE_CHECK)
        batch.drop_column('quick_scan')
