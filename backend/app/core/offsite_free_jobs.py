"""The background jobs that free and restore a volume (NEH-227 follow-up).

Hashing a volume's masters takes minutes on a Pi, past the proxy's read
timeout, so the routes refuse what can be refused at once and run the rest
as a job: start_free and start_restore make an OffsiteJob and hand it to
the registry, offsite_jobs, which runs one job per volume at a time, holds
the volume for file changes while it runs, counts it as unit activity, and
keeps a finished job readable for FINISHED_JOB_TTL. offsite_jobs is the
one registry the backend process has.

The free is in app.core.offsite_freeing and the restore in
app.core.offsite_restore. This module logs under app.core.offsite_free.

Its tests are in backend/tests/unit (test_offsite_free*.py,
test_offsite_job_registry.py, test_storage_reserve_and_freeable.py) and
backend/tests/integration (test_pg_offsite_restore_delete.py); run them
with pytest from backend/.

Version: 0.5.0
"""

import logging
import threading
import time
import uuid
from typing import Callable, Optional

from sqlalchemy.orm import Session

from app.core.catalogue_backup import VerificationUnavailable
from app.core import unit_activity
from app.core.storage_override import StorageUnavailableError
from app.core.offsite_free import FreeRefused, JOB_RUNNING_MESSAGE, LISTING_MESSAGE, _Hold
from app.core.offsite_freeing import _prepare_free
from app.core.offsite_restore import _restore_work
from app.core import offsite_freeing, offsite_restore

logger = logging.getLogger("app.core.offsite_free")


# ---------------------------------------------------------------------------
# Background jobs
# ---------------------------------------------------------------------------

class OffsiteJob:
    def __init__(self, volume_id: int, action: str):
        self.id = uuid.uuid4().hex
        self.volume_id = volume_id
        self.action = action            # "free" | "restore"
        self.state = "queued"           # queued | running | done | failed
        self.result: Optional[dict] = None
        self.error: Optional[str] = None
        self.created_at = time.time()
        self.finished_at: Optional[float] = None
        # Counted as offsite work in progress (app.core.unit_activity) from
        # its reservation until its thread ends or it is discarded.
        self.counted = False

    def to_dict(self) -> dict:
        return {"job_id": self.id, "volume_id": self.volume_id, "action": self.action,
                "state": self.state, "result": self.result, "error": self.error}


# How long a finished job stays readable. The job id is known only to the
# page that started the job, which polls it until it ends, so a result is
# normally read within one poll of its end; a day also covers a tab left
# asleep overnight. Bounded by time, not by a count per volume, because a
# count would keep every volume's last results for as long as the backend
# runs, which no reader needs. A job dropped here answers 404, which the
# page reports as a lost job.
FINISHED_JOB_TTL = 24 * 3600


class OffsiteJobRegistry:
    """One free or restore per volume at a time, in this process (the appliance runs one).

    Finished jobs are dropped FINISHED_JOB_TTL after they end, when the next
    job is reserved; a queued or running job is never dropped.

    Each job is counted as offsite work in progress (app.core.unit_activity)
    from its reservation until its thread ends, so a running job prevents a
    restart and pairing waits for it; a reservation is refused with 503
    `backend_restarting` while a restart is pending or pairing is applying
    a link.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._jobs: dict = {}
        self._active: dict = {}

    def _drop_expired(self) -> None:
        """Drop the jobs that finished more than FINISHED_JOB_TTL ago. Called under the lock."""
        cutoff = time.time() - FINISHED_JOB_TTL
        for job_id in [j.id for j in self._jobs.values()
                       if j.finished_at is not None and j.finished_at < cutoff]:
            job = self._jobs.pop(job_id)
            if self._active.get(job.volume_id) == job_id:
                del self._active[job.volume_id]

    def reserve(self, volume_id: int, action: str) -> OffsiteJob:
        with self._lock:
            self._drop_expired()
            active = self._jobs.get(self._active.get(volume_id))
            if active is not None and active.state in ("queued", "running"):
                raise FreeRefused(JOB_RUNNING_MESSAGE, detail={"job_id": active.id})
            try:
                unit_activity.enter(unit_activity.OFFSITE_JOB)
            except unit_activity.Refused:
                raise FreeRefused(unit_activity.REFUSAL_MESSAGE, status_code=503,
                                  detail={"code": unit_activity.BACKEND_RESTARTING},
                                  headers={"Retry-After": str(unit_activity.RETRY_AFTER_SECONDS)}) from None
            job = OffsiteJob(volume_id, action)
            job.counted = True
            self._jobs[job.id] = job
            self._active[volume_id] = job.id
            return job

    def _uncount(self, job: OffsiteJob) -> None:
        with self._lock:
            counted, job.counted = job.counted, False
        if counted:
            unit_activity.leave(unit_activity.OFFSITE_JOB)

    def discard(self, job: OffsiteJob) -> None:
        with self._lock:
            self._jobs.pop(job.id, None)
            if self._active.get(job.volume_id) == job.id:
                del self._active[job.volume_id]
        self._uncount(job)

    def get(self, job_id: str) -> Optional[OffsiteJob]:
        with self._lock:
            return self._jobs.get(job_id)

    def active(self, action: str) -> list:
        """The jobs of `action` queued or running, as {volume_id, job_id, state}; no result."""
        with self._lock:
            return [{"volume_id": j.volume_id, "job_id": j.id, "state": j.state}
                    for j in self._jobs.values() if j.action == action and j.state in ("queued", "running")]

    def run(self, job: OffsiteJob, work: Callable[[], dict], hold: _Hold) -> None:
        def target():
            job.state = "running"
            try:
                job.result = work()
                job.state = "done"
            except VerificationUnavailable as exc:
                job.state, job.error = "failed", f"{LISTING_MESSAGE} ({exc})"
            except FreeRefused as exc:
                job.state, job.error = "failed", exc.message
            except StorageUnavailableError as exc:
                # The drive the projects root is on is gone or not writable
                # (restore checks before each file it writes). Its message is
                # the operator's; a traceback says nothing more.
                job.state, job.error = "failed", str(exc)
                logger.warning("Offsite %s job for volume %s stopped: %s", job.action, job.volume_id, exc)
            except Exception as exc:
                job.state, job.error = "failed", str(exc)[:500]
                logger.exception("Offsite %s job for volume %s failed", job.action, job.volume_id)
            finally:
                hold.release()
                job.finished_at = time.time()
                with self._lock:
                    if self._active.get(job.volume_id) == job.id:
                        del self._active[job.volume_id]
                self._uncount(job)

        try:
            threading.Thread(target=target, name=f"offsite-{job.action}", daemon=True).start()
        except BaseException:
            hold.release()
            self.discard(job)
            raise


offsite_jobs = OffsiteJobRegistry()


def _in_own_session(fn: Callable[[Session], dict]) -> Callable[[], dict]:
    def work():
        from app.core.db import SessionLocal

        db = SessionLocal()
        try:
            return fn(db)
        finally:
            db.close()
    return work


def start_free(db: Session, volume_id: int, actor: Optional[str]) -> OffsiteJob:
    """Check what can be refused now, then free in the background. Raises FreeRefused."""
    job = offsite_jobs.reserve(volume_id, "free")
    # Every exit after the reservation releases it: a refusal or any error
    # here discards the job, and run() releases it when its thread ends (or
    # discards it when the thread cannot be started).
    try:
        volume, hold = _prepare_free(db, volume_id)
        stem = volume.filename_stem
    except BaseException:
        offsite_jobs.discard(job)
        raise
    offsite_jobs.run(job, _in_own_session(lambda s: offsite_freeing._free_work(s, volume_id, stem, actor)), hold)
    return job


def start_restore(db: Session, volume_id: int, actor: Optional[str]) -> OffsiteJob:
    job = offsite_jobs.reserve(volume_id, "restore")
    # Every exit after the reservation releases it: a refusal or any error
    # here discards the job, and run() releases it when its thread ends (or
    # discards it when the thread cannot be started).
    try:
        volume, hold = offsite_restore._prepare_restore(db, volume_id)
        stem = volume.filename_stem
    except BaseException:
        offsite_jobs.discard(job)
        raise
    offsite_jobs.run(job, _in_own_session(lambda s: _restore_work(s, volume_id, stem, actor)), hold)
    return job
