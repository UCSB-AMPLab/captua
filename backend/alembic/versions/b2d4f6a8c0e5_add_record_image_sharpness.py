"""add each image's sharpness score to record_images

Revision ID: b2d4f6a8c0e5
Revises: 600735f4205d
Create Date: 2026-12-08 12:00:00.000000

Each page capture's sharpness score (app.core.sharpness) is stored with its
image, for the warning on a picture markedly less sharp than its camera's
earlier pictures in the volume:

  record_images.sharpness  Float, nullable: the score of the picture, from
                           a reduced grey copy of it; null when the picture
                           has no detail to judge, could not be read, or was
                           taken before this revision

No backfill: images captured before this revision have no score, and the
warning counts only scored pictures.

Downgrade drops the column; the scores are lost.

Written with batch_alter_table so it also runs on SQLite.

Version: 0.5.0
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b2d4f6a8c0e5'
down_revision: Union[str, None] = '600735f4205d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('record_images') as batch:
        batch.add_column(sa.Column('sharpness', sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('record_images') as batch:
        batch.drop_column('sharpness')
