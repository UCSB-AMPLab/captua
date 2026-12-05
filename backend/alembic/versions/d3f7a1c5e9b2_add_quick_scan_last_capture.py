"""add quick scan last capture: the time a session's last picture was stored, for expiry

Revision ID: d3f7a1c5e9b2
Revises: a9c3e5f7b2d4
Create Date: 2026-12-05 12:00:00.000000

Uncollected quick-scan pictures are kept 7 days after the session's last
capture (app.core.quick_scan_expiry). `last_activity_at` also moves on a
deletion, and on a start, so it cannot be that clock.

- `quick_scan_sessions.last_capture_at` (DateTime, nullable): set each
  time a picture is stored (app.core.quick_scan.store_picture). Existing
  sessions get the time of their newest picture, or stay null when they
  have none, in which case expiry counts from `started_at`.

Downgrade drops the column.

Written with batch_alter_table so it also runs on SQLite.

Version: 0.5.0
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd3f7a1c5e9b2'
down_revision: Union[str, None] = 'a9c3e5f7b2d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('quick_scan_sessions') as batch:
        batch.add_column(sa.Column('last_capture_at', sa.DateTime(), nullable=True))
    op.execute(sa.text(
        "UPDATE quick_scan_sessions SET last_capture_at = "
        "(SELECT max(created_at) FROM quick_scan_images WHERE quick_scan_images.session_id = quick_scan_sessions.id)"
    ))


def downgrade() -> None:
    with op.batch_alter_table('quick_scan_sessions') as batch:
        batch.drop_column('last_capture_at')
