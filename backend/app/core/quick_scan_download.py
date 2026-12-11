"""A quick scan's pictures as one ZIP download.

zip_stream reads the session's pictures through the descriptor chain
(app.core.quick_scan._Folder, open_picture) and streams them as a ZIP,
stored and not compressed, in chunks (_Sink, _zip_chunks); a picture that
cannot be read ends the stream (`quick_scan_picture_unreadable`). The
download is recorded (_mark_downloaded) only while the session's revision
is the one read when the ZIP began. counted_stream counts the stream for
its session while it is sent (app.core.quick_scan.stream_started and
stream_ended), and download_name names the file.

The rules are in app.core.quick_scan. This module logs under
app.core.quick_scan.

Its tests are in backend/tests/unit (test_quick_scan*.py,
test_camera_hold.py); run them with pytest from backend/.

Version: 0.5.0
"""

from __future__ import annotations

import logging
import zipfile
from typing import Iterator, Optional

from app.models.quick_scan import QuickScanImage, QuickScanSession
from app.core.quick_scan import (
    PICTURE_UNREADABLE, PICTURE_UNREADABLE_MESSAGE, QuickScanRefused, ZIP_CHUNK, folder_name,
    open_picture, stream_ended, stream_started,
)
from app.core import quick_scan

logger = logging.getLogger("app.core.quick_scan")


# ---------------------------------------------------------------------------
# The download
# ---------------------------------------------------------------------------

class _Sink:
    """A write-only stream that keeps what is written until it is taken; zipfile treats it as not seekable."""

    def __init__(self):
        self._parts: list = []
        self._written = 0

    def write(self, data) -> int:
        self._parts.append(bytes(data))
        self._written += len(data)
        return len(data)

    def tell(self) -> int:
        return self._written

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        data = b"".join(self._parts)
        self._parts = []
        return data


def _mark_downloaded(session_id: str, as_of: int) -> None:
    """Set downloaded_at, in a session of its own, when the session still holds what the ZIP was built from.

    The 24 hours start from it (app.core.quick_scan_expiry): the kept time
    since the download starts at minus the time already passed since the
    last accounting.
    """
    from app.core.db import SessionLocal
    from app.core.quick_scan_expiry import pending

    db = SessionLocal()
    try:
        (db.query(QuickScanSession)
           .filter(QuickScanSession.id == session_id, QuickScanSession.state == "open",
                   QuickScanSession.revision == as_of)
           .update({QuickScanSession.downloaded_at: quick_scan.utcnow(), QuickScanSession.kept_since_download: -pending()},
                   synchronize_session=False))
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.warning(f"Could not record the download of quick scan {session_id}: {exc}")
    finally:
        db.close()


def zip_stream(session: QuickScanSession, chunk_size: int = ZIP_CHUNK, *, record: bool = True) -> Iterator[bytes]:
    """The session's pictures as a ZIP with no compression, in chunks; downloaded_at is set after the last one.

    With `record` False (an administrator's copy for recovery,
    app.api.quick_scan_admin), downloaded_at is never set and the revision
    is not read: the ZIP is a copy and changes nothing.

    The pictures, their names and the session's revision are read
    here, from the session's database session, and each picture is checked
    to open as a regular file (open_picture), before the stream starts:
    409 `quick_scan_picture_unreadable` when one does not, so a ZIP that
    lacks a picture is never recorded as a download. Each picture is opened
    again in the same way as it is written into the ZIP; nothing is staged.
    When the stream is closed before its end (the connection dropped, the
    unit restarted), or a picture cannot be opened then, downloaded_at is
    left as it was.
    """
    from sqlalchemy.orm import object_session

    db = object_session(session)
    images = (db.query(QuickScanImage).filter(QuickScanImage.session_id == session.id)
                .order_by(QuickScanImage.seq).all())
    for image in images:
        opened = open_picture(session, image)
        if opened is None:
            raise QuickScanRefused(409, PICTURE_UNREADABLE, PICTURE_UNREADABLE_MESSAGE)
        opened[0].close()
    folder = folder_name(session)
    pictures = [(image, f"{folder}/{folder}_{n:04d}.jpg") for n, image in enumerate(images, start=1)]
    return _zip_chunks(session, pictures, session.revision if record else None, chunk_size)


def _zip_chunks(session: QuickScanSession, pictures: list, as_of: Optional[int], chunk_size: int) -> Iterator[bytes]:
    session_id = session.id
    sink = _Sink()
    with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
        for image, arcname in pictures:
            opened = open_picture(session, image)
            if opened is None:
                raise QuickScanRefused(409, PICTURE_UNREADABLE, PICTURE_UNREADABLE_MESSAGE)
            source, size = opened
            info = zipfile.ZipInfo(arcname, date_time=image.created_at.timetuple()[:6])
            info.compress_type = zipfile.ZIP_STORED
            info.file_size = size
            with source, archive.open(info, "w") as target:
                for chunk in iter(lambda: source.read(chunk_size), b""):
                    target.write(chunk)
                    data = sink.take()
                    if data:
                        yield data
            data = sink.take()
            if data:
                yield data
    yield sink.take()
    if as_of is not None:
        _mark_downloaded(session_id, as_of)


async def counted_stream(session_id: str, chunks: Iterator[bytes]):
    """The ZIP's chunks for a StreamingResponse, with the session counted as streaming while they are sent.

    The count is raised when the first chunk is asked for and lowered in a
    `finally`, so it returns to zero whether the stream ends, fails or is
    abandoned: when the client disconnects, Starlette cancels the task that
    sends the body, and the cancellation is raised here at the await, which
    runs the `finally` at once; the ZIP's generator is then closed, which
    closes the picture it was reading. A stream that never starts is never
    counted. The chunks are read in a worker thread, as Starlette reads any
    plain iterator.
    """
    from starlette.concurrency import iterate_in_threadpool

    stream_started(session_id)
    try:
        async for chunk in iterate_in_threadpool(chunks):
            yield chunk
    finally:
        stream_ended(session_id)
        close = getattr(chunks, "close", None)
        if close is not None:
            close()


def download_name(session: QuickScanSession) -> str:
    return f"{folder_name(session)}.zip"
