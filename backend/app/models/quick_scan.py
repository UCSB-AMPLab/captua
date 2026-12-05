"""Quick scan sessions and their pictures (app.core.quick_scan).

A quick scan is a set of JPEG pictures taken with the unit's cameras by one
person, kept on the unit until that person collects them. It is never a
project, volume, record or image: none of these tables is read by the
offsite upload, freeing, the activity totals or a volume's figures, and no
manifest names its files.

**quick_scan_sessions**: one row per session.

- `id`: a uuid4 in hex, 32 characters. It also names the session's folder,
  `<root>/.captua-quick-scan/<id>/` (app.core.paths.QUICK_SCAN_DIR).
- `owner_id`, `owner_username`: who started it. The foreign key is set null
  when the account is deleted; the username stays.
- `root`: the projects root the session was started on. Its pictures are
  read from there; a capture is refused once the active root differs.
- `started_at`, `last_activity_at`: naive UTC; the last activity is the
  last capture or deletion.
- `last_capture_at`: naive UTC, the time the last picture was stored; null
  until the first. A fact for the screen and the log: expiry does not
  compute with it, nor with any other time of the unit's clock.
- `kept_since_capture`, `kept_since_download`: how long Captua has kept
  the pictures, in seconds, since the last capture (or the start) and
  since the recorded download, as of the last accounting
  (app.core.quick_scan_expiry). A capture sets the first, and a recorded
  download the second, to minus the time already passed since that
  accounting, so the next accounting brings it to the time since the
  event; either can therefore be slightly negative.
- `keep_floor`: the least time, in seconds as of the last accounting, the
  pictures are still kept; set by a deletion that clears a recorded
  download, so the deletion never brings the removal forward. Lowered by
  each accounting, never below 0; a capture clears it.
- `finished_at`: when the person finished taking pictures; null until then.
- `downloaded_at`: when a download of every picture was sent to the end;
  null until then. `POST .../collected` needs it.
- `next_seq`: the number the next picture takes, from 1. Numbers are never
  reused within a session.
- `next_capture_no`: the number the next capture takes, from 1; reserved
  with its pictures' numbers, so two captures never share one.
- `revision`: raised by every capture and deletion (app.core.quick_scan.touch),
  from 0. A download is recorded only while the revision is still the one
  read when its ZIP began.
- `state`: `open`, or `removing` while the files are being removed
  (`check_quick_scan_session_state`). At most one open session per owner
  (`uq_quick_scan_one_open_per_owner`).

**quick_scan_accounting**: one row (`id` 1), `wall_at`: the unit's clock
at the last accounting, from which the time the backend was not running is
credited at its next start (app.core.quick_scan_expiry).

**quick_scan_unnamed_folders**: one row per session folder under
`.captua-quick-scan` that no session row names: `id` (the folder's name),
`root`, `kept` (seconds of kept time since it was first seen, as the
sessions' counters) and `first_seen_at` (the unit's clock then, a fact).

**quick_scan_images**: one row per picture.

- `seq`: its number in the session, unique there; the files are
  `<nnnn>.jpg` and `thumbnails/<nnnn>.jpg`.
- `capture_no`: the capture it came from; the two pictures of one capture
  with both cameras share it, numbered in reading order: the right
  camera's picture (even/verso page) first, then the left camera's
  (odd/recto page).
- `side`: `left` or `right`, the camera that took it.
- `filename`, `thumbnail`: the two file names, in the session's folder and
  its `thumbnails/`.
- `size`, `sha256`: the master's size and digest when it was stored.
- `client_capture_id`: the client's id for the capture request, so a
  repeated request is answered from the pictures it stored
  (`uq_quick_scan_images_client_capture`).

Version: 0.5.0
"""

from datetime import datetime, timezone

from sqlalchemy import (BigInteger, CheckConstraint, Column, DateTime, Float, ForeignKey, Index, Integer, String,
                        UniqueConstraint, text)
from sqlalchemy.orm import relationship

from app.core.db import Base

SESSION_STATES = ("open", "removing")
SESSION_STATE_CHECK = "state IN ('open', 'removing')"
IMAGE_SIDES = ("left", "right")
IMAGE_SIDE_CHECK = "side IN ('left', 'right')"
ONE_OPEN_PER_OWNER_WHERE = "state = 'open' AND owner_id IS NOT NULL"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class QuickScanSession(Base):
    __tablename__ = "quick_scan_sessions"

    id = Column(String(32), primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL", name="quick_scan_sessions_owner_id_fkey"),
                      nullable=True)
    owner_username = Column(String(150), nullable=False)
    root = Column(String(1024), nullable=False)
    started_at = Column(DateTime, nullable=False, default=_utcnow)
    last_activity_at = Column(DateTime, nullable=False, default=_utcnow)
    finished_at = Column(DateTime, nullable=True)
    downloaded_at = Column(DateTime, nullable=True)
    last_capture_at = Column(DateTime, nullable=True)
    kept_since_capture = Column(Float, nullable=False, default=0.0, server_default=text("0"))
    kept_since_download = Column(Float, nullable=False, default=0.0, server_default=text("0"))
    keep_floor = Column(Float, nullable=False, default=0.0, server_default=text("0"))
    next_seq = Column(Integer, nullable=False, default=1, server_default=text("1"))
    next_capture_no = Column(Integer, nullable=False, default=1, server_default=text("1"))
    revision = Column(Integer, nullable=False, default=0, server_default=text("0"))
    state = Column(String(16), nullable=False, default="open", server_default=text("'open'"))

    images = relationship("QuickScanImage", back_populates="session", cascade="all, delete-orphan",
                          passive_deletes=True, order_by="QuickScanImage.seq")

    __table_args__ = (
        CheckConstraint(SESSION_STATE_CHECK, name="check_quick_scan_session_state"),
        Index("uq_quick_scan_one_open_per_owner", "owner_id", unique=True,
              postgresql_where=text(ONE_OPEN_PER_OWNER_WHERE), sqlite_where=text(ONE_OPEN_PER_OWNER_WHERE)),
    )


class QuickScanImage(Base):
    __tablename__ = "quick_scan_images"

    id = Column(Integer, primary_key=True)
    session_id = Column(String(32), ForeignKey("quick_scan_sessions.id", ondelete="CASCADE",
                                               name="quick_scan_images_session_id_fkey"),
                        nullable=False, index=True)
    seq = Column(Integer, nullable=False)
    capture_no = Column(Integer, nullable=False)
    side = Column(String(8), nullable=False)
    filename = Column(String(32), nullable=False)
    thumbnail = Column(String(32), nullable=True)
    size = Column(BigInteger, nullable=False)
    sha256 = Column(String(64), nullable=False)
    client_capture_id = Column(String(64), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)

    session = relationship("QuickScanSession", back_populates="images")

    __table_args__ = (
        UniqueConstraint("session_id", "seq", name="uq_quick_scan_images_session_seq"),
        UniqueConstraint("session_id", "client_capture_id", "side", name="uq_quick_scan_images_client_capture"),
        CheckConstraint(IMAGE_SIDE_CHECK, name="check_quick_scan_image_side"),
    )


class QuickScanAccounting(Base):
    __tablename__ = "quick_scan_accounting"

    id = Column(Integer, primary_key=True)
    wall_at = Column(DateTime, nullable=False)


class QuickScanUnnamedFolder(Base):
    __tablename__ = "quick_scan_unnamed_folders"

    id = Column(String(32), primary_key=True)
    root = Column(String(1024), nullable=False)
    kept = Column(Float, nullable=False, default=0.0, server_default=text("0"))
    first_seen_at = Column(DateTime, nullable=False, default=_utcnow)
