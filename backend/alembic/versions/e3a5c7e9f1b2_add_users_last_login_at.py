"""add users.last_login_at: each account's last successful sign-in (NEH-226)

Revision ID: e3a5c7e9f1b2
Revises: d2f4a6c8e0b1
Create Date: 2026-12-04 12:30:00.000000

See app/models/user.py for what the column means.

- `last_login_at` DateTime (UTC, no zone, as `created_at`), NULL: written
  by POST /auth/login when a sign-in succeeds.

No backfill: every account reads NULL until it next signs in. The system
log holds earlier sign-ins (`login_success`), but a username can belong to
a deleted account and then to a new one, so it is not read back.

Downgrade drops the column; the times it held are lost.

Version: 0.5.0
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e3a5c7e9f1b2'
down_revision: Union[str, None] = 'd2f4a6c8e0b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('users') as batch:
        batch.add_column(sa.Column('last_login_at', sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('users') as batch:
        batch.drop_column('last_login_at')
