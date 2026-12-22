"""record which manifest Fisqua published for each volume

Revision ID: c1e3a5b7d9f2
Revises: b2d4f6a8c0e5
Create Date: 2026-12-21 12:00:00.000000

Contract 1.2 §9.2 and §9.3, as amended 2026-12-21: a Fisqua admin can ask
for a retake on a published volume, and a newer manifest must still hold
every published opening, in the same order. The unit records which manifest
was published, so it can refuse to delete those records or change their
order (app.core.published_records):

  fisqua_status.published_manifest_id  String(36), nullable: the newest
                                       sent manifest Fisqua reported
                                       `published`; null until the status
                                       poll finds one

Backfill: a row whose status is already `published` and whose manifest_id
is set takes that manifest_id, so its records are protected from the first
request after the upgrade. That manifest can be older than the volume's
newest sent one, which the poll itself would not record; Fisqua reported it
published either way. Every other row stays null until a poll finds the
volume published.

Downgrade drops the column; the record of which manifest was published is
lost, and the status rows stay.

Written with batch_alter_table so it also runs on SQLite.

Version: 0.5.0
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c1e3a5b7d9f2'
down_revision: Union[str, None] = 'b2d4f6a8c0e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('fisqua_status') as batch:
        batch.add_column(sa.Column('published_manifest_id', sa.String(length=36), nullable=True))
    # A volume the poll already left at `published` is protected from the
    # first request after the upgrade, not from the next poll.
    op.execute("UPDATE fisqua_status SET published_manifest_id = manifest_id "
               "WHERE status = 'published' AND manifest_id IS NOT NULL")


def downgrade() -> None:
    with op.batch_alter_table('fisqua_status') as batch:
        batch.drop_column('published_manifest_id')
