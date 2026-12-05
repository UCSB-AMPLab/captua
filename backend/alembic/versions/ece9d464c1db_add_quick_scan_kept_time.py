"""add quick scan kept time: counters of how long Captua has kept each session's pictures, for expiry

Revision ID: ece9d464c1db
Revises: d3f7a1c5e9b2
Create Date: 2026-12-05 18:00:00.000000

Expiry measures how long Captua has kept the pictures, not the difference
of two readings of the unit's clock (app.core.quick_scan_expiry): a unit
has no battery clock and starts as many days behind as it was switched
off.

- `quick_scan_sessions.kept_since_capture`, `kept_since_download` and
  `keep_floor` (Float seconds, NOT NULL, server default 0).
- `quick_scan_accounting` (one row, `id` 1): `wall_at`, the unit's clock at
  the last accounting, from which the time the backend was not running is
  credited at its next start. Written with the clock at upgrade.
- `quick_scan_unnamed_folders`: `id` (String(32), the folder's name),
  `root`, `kept` (Float seconds) and `first_seen_at`.

Existing sessions start their counters from the unit's clock at upgrade:
kept since the last capture (or the start) and since the recorded
download, each capped at 7 days less one hour, the cap of a start's
credit, and never below 0.

Downgrade drops the tables and the columns.

Written with batch_alter_table so it also runs on SQLite.

Version: 0.5.0
"""
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ece9d464c1db'
down_revision: Union[str, None] = 'd3f7a1c5e9b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CAP_SECONDS = 7 * 86400 - 3600


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _as_datetime(value):
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value))


def _kept(now: datetime, since) -> float:
    since = _as_datetime(since)
    if since is None:
        return 0.0
    return float(min(CAP_SECONDS, max(0.0, (now - since).total_seconds())))


def upgrade() -> None:
    with op.batch_alter_table('quick_scan_sessions') as batch:
        batch.add_column(sa.Column('kept_since_capture', sa.Float(), server_default=sa.text('0'), nullable=False))
        batch.add_column(sa.Column('kept_since_download', sa.Float(), server_default=sa.text('0'), nullable=False))
        batch.add_column(sa.Column('keep_floor', sa.Float(), server_default=sa.text('0'), nullable=False))
    op.create_table(
        'quick_scan_accounting',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('wall_at', sa.DateTime(), nullable=False),
    )
    op.create_table(
        'quick_scan_unnamed_folders',
        sa.Column('id', sa.String(32), primary_key=True),
        sa.Column('root', sa.String(1024), nullable=False),
        sa.Column('kept', sa.Float(), server_default=sa.text('0'), nullable=False),
        sa.Column('first_seen_at', sa.DateTime(), nullable=False),
    )
    conn = op.get_bind()
    now = _utcnow()
    rows = conn.execute(sa.text(
        "SELECT id, started_at, last_capture_at, downloaded_at FROM quick_scan_sessions")).all()
    for sid, started_at, last_capture_at, downloaded_at in rows:
        conn.execute(sa.text("UPDATE quick_scan_sessions SET kept_since_capture = :c, kept_since_download = :d "
                             "WHERE id = :id"),
                     {"id": sid, "c": _kept(now, last_capture_at or started_at), "d": _kept(now, downloaded_at)})
    conn.execute(sa.text("INSERT INTO quick_scan_accounting (id, wall_at) VALUES (1, :now)"), {"now": now})


def downgrade() -> None:
    op.drop_table('quick_scan_unnamed_folders')
    op.drop_table('quick_scan_accounting')
    with op.batch_alter_table('quick_scan_sessions') as batch:
        batch.drop_column('keep_floor')
        batch.drop_column('kept_since_download')
        batch.drop_column('kept_since_capture')
