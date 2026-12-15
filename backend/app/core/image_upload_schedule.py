"""The in-process schedule of the offsite image upload (ImageUploadScheduler and
its one instance, image_upload_scheduler), which runs
app.core.image_upload.run_image_upload.

Its tests are in backend/tests/unit (test_image_upload.py and the others that import
app.core.image_upload or this module); run them with pytest from backend/.

Version: 0.5.0
"""

import logging
import threading
from typing import Optional

from app.core import config
from app.core.scheduler_control import StoppableWorker
from app.core.image_upload import run_image_upload
from app.core.image_upload_keys import is_enabled, sweep_staging

logger = logging.getLogger("app.core.image_upload")


# ---------------------------------------------------------------------------
# Schedule
# ---------------------------------------------------------------------------

# What ImageUploadScheduler.run_now answers.
RUN_STARTED = "started"
RUN_RUNNING = "running"
RUN_NOT_SCHEDULED = "not_scheduled"


class ImageUploadScheduler(StoppableWorker):
    """In-process schedule for the image upload, beside the catalogue backup's.

    The same single-process assumption as CatalogueBackupScheduler.start, and
    the same delay and interval settings. A run drains every pending object
    one at a time, then waits for the interval. It starts while the upload
    hold exists, and each run reads the hold (run_image_upload), so the hold
    is created and removed without a restart. stop() is checked between
    objects; an upload in progress when the process exits is finished by
    nobody, and the next run's listing decides what it left.

    wake() starts a run now instead of at the end of the wait: a handover
    calls it, so a volume handed over is uploaded, verified and sent to
    Fisqua (the tick's send pass) without waiting out the interval. The loop
    waits on one Event that wake() and stop() both set, and clears it before
    each run, so a wake during a run queues one more run, however many wakes
    come, and no second run ever starts beside the first. The hold, the
    Fisqua call budget and its cooldowns apply to a woken run as to any.

    run_now() is wake() for a person (POST /system/offsite/upload-run): it
    starts a run only when none is going, and says which happened
    (RUN_STARTED, RUN_RUNNING, or RUN_NOT_SCHEDULED when no schedule runs).
    run_in_progress() is true from the moment the loop leaves its wait for
    a tick until the tick ends; both read and change that state under one
    lock, so a run_now() that finds no run going sets the wake before the
    loop can start a run without it.
    """

    def __init__(self) -> None:
        self._stop = threading.Event()
        # Set by wake() and by stop(): ends the loop's wait early.
        self._wake = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.last_result: Optional[dict] = None
        self.last_fisqua_result: Optional[dict] = None
        # True while the loop runs a tick (run_in_progress); under _state_lock.
        self._busy = False
        self._state_lock = threading.Lock()

    def start(self) -> bool:
        sweep_staging()
        if not is_enabled():
            logger.info("Offsite image upload is not configured; no schedule started")
            return False
        if self._thread is not None and self._thread.is_alive():
            return True
        self._stop.clear()
        self._wake.clear()
        self._thread = threading.Thread(target=self._loop, name="image-upload", daemon=True)
        self._thread.start()
        return True

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        # A worker still alive is kept, so worker_alive() and wait_stopped()
        # never report a live thread as gone.
        if thread is not None and not thread.is_alive() and self._thread is thread:
            self._thread = None

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def wake(self) -> None:
        """Start a run now rather than at the end of the wait; one more after a run in progress.

        Does nothing when no schedule is running (offsite not configured).
        """
        if self.is_running():
            self._wake.set()

    def run_in_progress(self) -> bool:
        """Whether the schedule is running a tick now."""
        with self._state_lock:
            return self._busy and self.is_running()

    def run_now(self) -> str:
        """Start a run now unless one is going (class docstring). Returns RUN_STARTED, RUN_RUNNING or RUN_NOT_SCHEDULED."""
        with self._state_lock:
            if not self.is_running():
                return RUN_NOT_SCHEDULED
            if self._busy:
                return RUN_RUNNING
            self._wake.set()
            return RUN_STARTED

    def _wait(self, seconds: float) -> bool:
        """Wait `seconds` or until woken; clear the wake. True when stopping; otherwise a tick is starting."""
        self._wake.wait(seconds)
        with self._state_lock:
            self._wake.clear()
            stopping = self._stop.is_set()
            self._busy = not stopping
        return stopping

    def _loop(self) -> None:
        try:
            if self._wait(config.settings.OFFSITE_BACKUP_DELAY_SECONDS):
                return
            while True:
                try:
                    self.tick()
                finally:
                    with self._state_lock:
                        self._busy = False
                if self._wait(config.settings.OFFSITE_BACKUP_INTERVAL_SECONDS):
                    return
        finally:
            with self._state_lock:
                self._busy = False

    def tick(self) -> Optional[dict]:
        from app.core.db import SessionLocal

        db = SessionLocal()
        try:
            try:
                self.last_result = run_image_upload(db, stop=self._stop)
            except Exception:
                logger.exception("Scheduled image upload raised")
                self.last_result = None
            # After the upload, in this thread: a manifest waits for its
            # volume's objects to be verified, which only this run does, so
            # a volume received in this run is sent in this tick, and its
            # manifest is never built while this run is changing what it
            # reads (app.core.fisqua_outbox).
            if not self._stop.is_set():
                from app.core.fisqua_outbox_send import run_fisqua_outbox

                db.rollback()
                self.last_fisqua_result = run_fisqua_outbox(db, stop=self._stop)
            return self.last_result
        finally:
            db.close()


image_upload_scheduler = ImageUploadScheduler()
