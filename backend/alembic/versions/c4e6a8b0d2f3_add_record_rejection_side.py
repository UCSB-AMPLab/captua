"""add record_rejections.side: which image of a pair Fisqua rejected (contract 1.3)

Revision ID: c4e6a8b0d2f3
Revises: a3c5e7f9b1d4
Create Date: 2026-12-04 09:00:00.000000

Contract 1.3 §9.5 gives `side` on Fisqua's rejection of an opening with two
images: "left", "right" or "both", by the images' roles. app.core.
fisqua_decisions keeps it on the RecordRejection it writes, so the operator
sees which page to fix; the pair is still retaken whole. A nullable
String(5), held to those three values or null by
`check_record_rejection_side`. Null is a rejection of the whole opening.

No backfill: a rejection written before this revision did not keep the
side, and stays null.

Downgrade drops the check and the column; the sides recorded are lost and
those rejections read as rejections of the whole opening.

Written with batch_alter_table so it also runs on SQLite.

Version: 0.4.1
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c4e6a8b0d2f3'
down_revision: Union[str, None] = 'a3c5e7f9b1d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CHECK = "side IS NULL OR side IN ('left','right','both')"


def upgrade() -> None:
    with op.batch_alter_table('record_rejections') as batch:
        batch.add_column(sa.Column('side', sa.String(length=5), nullable=True))
        batch.create_check_constraint('check_record_rejection_side', CHECK)


def downgrade() -> None:
    with op.batch_alter_table('record_rejections') as batch:
        batch.drop_constraint('check_record_rejection_side', type_='check')
        batch.drop_column('side')
