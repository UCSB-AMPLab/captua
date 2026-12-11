"""add collections.captures_adopted_into_id: the volume an adoption moved the captures into (NEH-424)

Revision ID: d2f4a6c8e0b1
Revises: a3c5e7f9b1d4
Create Date: 2026-12-04 12:00:00.000000

See app/models/collection.py for what the column means.

- `captures_adopted_into_id` Integer, NULL: the id of the volume an
  adoption moved this volume's captures into, written with
  `captures_adopted_at` in the adoption's transaction. Not a foreign key:
  the target may be deleted later, and the id is kept so that the volume
  read can say so.

No backfill: a volume an adoption closed before this revision keeps NULL,
and its page says only that the captures were moved into another volume.
The adoption's system log entry names the target, but it is not read back.

Downgrade drops the column; which volume each adoption moved the captures
into is lost.

Written with batch_alter_table so it also runs on SQLite.

Version: 0.5.0
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd2f4a6c8e0b1'
down_revision: Union[str, None] = 'a3c5e7f9b1d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('collections') as batch:
        batch.add_column(sa.Column('captures_adopted_into_id', sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('collections') as batch:
        batch.drop_column('captures_adopted_into_id')
