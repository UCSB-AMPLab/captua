"""The reduced preview of an image: a JPEG whose longer side is 1,600 px, kept on the card after a free.

Freeing (app.core.offsite_free) removes a volume's masters and RAW previews
from the card and keeps the thumbnails, which at 600 px are too small to
read a page by. The reduced preview sits between the two: big enough to
check a page, small enough to keep for every image (about 230 KB for a
document page, against 2.5 to 9 MB for the master).

It is a derivative, not an object of the offsite copy: Captua can always
make it again from the master, so it is neither uploaded nor verified, and
freeing neither counts nor removes it.

Where it is kept and what it is made from:

* In the volume's `thumbnails/`, as `img<image id>_1600.jpg`
  (app.core.paths.reduced_preview_of). Only an image in a volume's stem
  layout has one; an image in the name-based layout cannot be freed, so its
  master is always on the card.
* From the master when Pillow can read it (JPEG, PNG, WebP, TIFF), and for a
  RAW master from its full-size `_preview.jpg`, so the RAW is never decoded
  twice. A RAW master without a preview has none. A JPEG is decoded at half
  scale or less (Pillow's draft mode), the largest reduction at which both
  sides stay at least 1,600 px, before it is resized. EXIF orientation is
  applied, as for thumbnails (app.core.thumbnail).
* Written under `.<name>.<token>.part` and renamed into place, so a reader
  never sees half a file; app.core.volume_layout reads a leftover `.part`
  as a writer's temporary file.

When it is made:

* After each capture and upload is committed, on one background worker
  (submit), so the request that captured is not slowed. The worker makes
  one image at a time, at a lower CPU priority than the request threads.
* When an image is shown and its reduced preview is missing while its
  source is on the card (ensure, from GET /records/images/{id}/reduced).
  This is how images captured before this release get one.
* By a free, before any file is removed (app.core.offsite_free._free_work),
  for every image whose master or preview the free is about to remove.
  An image that cannot have one is still freed; the result counts it.

A reduced preview older than its source on the card is not the image's own,
and is made again (current). Its name carries only the image's id, and a
database restored from an earlier dump gives the ids taken since to the
next images, while the volume's folder keeps the earlier image's reduced
preview under that name. The next image's master, or its RAW preview, is
written after that file was made, so the file is older than its source.
Once the source is freed the file is kept as it is: a free makes it again
first when it is older (app.core.offsite_free._free_work).

An image freed before this release has no source on the card, so it has no
reduced preview until its volume is restored; the viewer shows its
thumbnail meanwhile.

Version: 0.5.0
"""

import logging
import os
import queue
import secrets
import threading
from pathlib import Path
from typing import Iterable, Optional, Tuple

from app.core.paths import (
    REDUCED_PREVIEW_PX, is_raw_suffix, preview_sidecar_of, reduced_preview_of, resolve_within_storage,
)

logger = logging.getLogger(__name__)

QUALITY = 85


def source_of(master: Path) -> Optional[Path]:
    """The file a reduced preview is made from, when it is on the card: the RAW preview for a RAW master, else the master."""
    if is_raw_suffix(master):
        source = resolve_within_storage(str(preview_sidecar_of(master)))
    else:
        source = master
    if source is None or not source.is_file():
        return None
    return source


def path_of(image_id: int, file_path: Optional[str]) -> Optional[Path]:
    """Where image `image_id`'s reduced preview is kept, confined to storage; None when it has none."""
    master = resolve_within_storage(file_path)
    if master is None:
        return None
    target = reduced_preview_of(master, image_id)
    if target is None:
        return None
    return resolve_within_storage(str(target))


def current(target: Path, file_path: Optional[str]) -> bool:
    """Whether the reduced preview at `target` is there and no older than its source on the card (module header).

    With no source on the card (the image is freed) a file that is there is
    taken as the image's.
    """
    try:
        made = target.stat().st_mtime
    except OSError:
        return False
    master = resolve_within_storage(file_path)
    source = source_of(master) if master is not None else None
    if source is None:
        return True
    try:
        return made >= source.stat().st_mtime
    except OSError:
        return True


def existing(image_id: int, file_path: Optional[str]) -> Optional[Path]:
    """The image's reduced preview when it is on the card and current, else None."""
    target = path_of(image_id, file_path)
    if target is None or not target.is_file() or not current(target, file_path):
        return None
    return target


def make(source: Path, target: Path) -> None:
    """Write the reduced preview of `source` to `target`. Raises on any failure, leaving no file at `target`."""
    from PIL import Image, ImageOps

    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.part")
    try:
        with Image.open(source) as img:
            # JPEG only: decode at the smallest DCT scale that keeps both sides at least 1,600 px.
            img.draft("RGB", (REDUCED_PREVIEW_PX, REDUCED_PREVIEW_PX))
            img = ImageOps.exif_transpose(img)
            if img.mode != "RGB":
                if img.mode in ("RGBA", "LA", "P"):
                    img = img.convert("RGBA")
                    flat = Image.new("RGB", img.size, (255, 255, 255))
                    flat.paste(img, mask=img.split()[-1])
                    img = flat
                else:
                    img = img.convert("RGB")
            img.thumbnail((REDUCED_PREVIEW_PX, REDUCED_PREVIEW_PX), Image.Resampling.LANCZOS)
            img.save(temp, format="JPEG", quality=QUALITY, optimize=True)
        os.replace(temp, target)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def ensure(image_id: int, file_path: Optional[str]) -> Optional[Path]:
    """The image's reduced preview, made now when it is missing or older than its source on the card; None when there is none.

    Raises StorageUnavailableError when the volume is on an override root
    that cannot take writes (as the thumbnail endpoint does), so nothing is
    written onto the card under the drive's mount point. Any failure to
    decode or write is logged and answered None.
    """
    from app.core.storage_override import refuse_writes_under_unusable_root

    target = path_of(image_id, file_path)
    if target is None:
        return None
    if target.is_file() and current(target, file_path):
        return target
    master = resolve_within_storage(file_path)
    source = source_of(master) if master is not None else None
    if source is None:
        return None
    refuse_writes_under_unusable_root([target])
    # An older file is another image's; it goes even if no new one can be made,
    # or it would be taken as this image's once the source is freed.
    try:
        target.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("Could not remove the earlier reduced preview %s: %s", target, exc)
        return None
    try:
        make(source, target)
    except Exception as exc:  # Pillow raises several kinds for a file it cannot read
        logger.warning("Could not make the reduced preview of image %s from %s: %s", image_id, source, exc)
        return None
    return target


# ---------------------------------------------------------------------------
# The background worker
# ---------------------------------------------------------------------------

class _Worker:
    """One daemon thread that makes reduced previews in the order they were submitted.

    `enabled` is False under the test suite (tests/conftest.py), so a
    capture made by a test leaves no file behind it at an unpredictable
    moment; a test of the worker turns it on.
    """

    def __init__(self) -> None:
        self.enabled = True
        self._queue: "queue.Queue[Tuple[int, str]]" = queue.Queue()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None

    def submit(self, items: Iterable[Tuple[int, Optional[str]]]) -> None:
        if not self.enabled:
            return
        for image_id, file_path in items:
            if file_path:
                self._queue.put((image_id, file_path))
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="reduced-previews", daemon=True)
                self._thread.start()

    def drain(self, timeout: float = 10.0) -> bool:
        """Wait until every submitted image has been handled; True when it was within `timeout`. For tests."""
        done = threading.Event()

        def wait():
            self._queue.join()
            done.set()

        threading.Thread(target=wait, daemon=True).start()
        return done.wait(timeout)

    def _run(self) -> None:
        # Below the request threads: on Linux each thread has its own nice value.
        try:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)
        except (AttributeError, OSError):
            pass
        while True:
            try:
                image_id, file_path = self._queue.get(timeout=60)
            except queue.Empty:
                return
            try:
                made = ensure(image_id, file_path)
                # The image may have been deleted while it was being made: its delete
                # unlinked nothing at this name, so the file would be left with no row.
                if made is not None and not _row_exists(image_id):
                    made.unlink(missing_ok=True)
            except Exception:
                logger.exception("Making the reduced preview of image %s failed", image_id)
            finally:
                self._queue.task_done()


def _row_exists(image_id: int) -> bool:
    from app.core.db import SessionLocal
    from app.models.record import RecordImage

    db = SessionLocal()
    try:
        return db.query(RecordImage.id).filter(RecordImage.id == image_id).first() is not None
    finally:
        db.close()


worker = _Worker()


def submit(items: Iterable[Tuple[int, Optional[str]]]) -> None:
    """Make the reduced previews of these (image id, stored master path) pairs on the background worker."""
    worker.submit(items)
