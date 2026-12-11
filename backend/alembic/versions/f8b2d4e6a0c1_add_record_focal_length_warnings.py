"""add the focal length warnings and their notice to records

Revision ID: f8b2d4e6a0c1
Revises: c4e6a8b0d2f3
Create Date: 2026-12-04 12:00:00.000000

Each page capture's focal length is stored with its image, in the existing
camera_settings.focal_length; this revision adds what is drawn from it, on
records (app.core.focal_length):

  focal_length_warnings      JSON, nullable: the warnings of the record's
                             latest capture (two images at different focal
                             lengths, or a camera moved since the start of
                             the volume), the record's flag
  focal_length_notice_at     DateTime, nullable: when a new warning raised
                             a notice the operator must dismiss
  focal_length_dismissed_at  DateTime, nullable: when it was dismissed
  focal_length_dismissed_by  String(255), nullable: by whom

No backfill: records captured before this revision have no focal length
stored, and no flag.

Downgrade drops the four columns; the warnings and dismissals are lost.

Written with batch_alter_table so it also runs on SQLite.

Version: 0.5.0
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f8b2d4e6a0c1'
down_revision: Union[str, None] = 'c4e6a8b0d2f3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('records') as batch:
        batch.add_column(sa.Column('focal_length_warnings', sa.JSON(), nullable=True))
        batch.add_column(sa.Column('focal_length_notice_at', sa.DateTime(), nullable=True))
        batch.add_column(sa.Column('focal_length_dismissed_at', sa.DateTime(), nullable=True))
        batch.add_column(sa.Column('focal_length_dismissed_by', sa.String(length=255), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('records') as batch:
        batch.drop_column('focal_length_dismissed_by')
        batch.drop_column('focal_length_dismissed_at')
        batch.drop_column('focal_length_notice_at')
        batch.drop_column('focal_length_warnings')
