"""The testing space's expiry dates, and the locks a purge takes (NEH-391).

A testing volume's testing_expires_at is its last capture plus the term
(expires_at, refresh_expiry, effective_expiry). While a purge removes a
volume its date is app.core.testing_space.REMOVING_AT, and a capture, an
upload or a move into its tree is refused (refuse_volume_being_removed,
refuse_joining_a_marked_tree). A purge takes the rows it removes with FOR
UPDATE SKIP LOCKED (_lock_free, _lock_tree) and refuses anything that is
not testing work (refuse_real_work, NotTestingWork).

The shift of every date by a new term is in app.core.testing_space
(_shift_expiry), the files in app.core.testing_space_files, and the purge
in app.core.testing_space_purge. This module logs under
app.core.testing_space.

Its tests are in backend/tests/unit (test_testing_space_*.py); run them
with pytest from backend/.

Version: 0.5.0
"""

from __future__ import annotations

from datetime import datetime as _datetime, timedelta as _timedelta, timezone as _timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.project_names import TESTING_PREFIX, TESTING_PROJECT_PREFIX
from app.core.testing_space import (
    REMOVING_AT, TESTING_RECORD_NEEDS_VOLUME, TESTING_RECORD_NEEDS_VOLUME_MESSAGE,
    not_found_detail,
)


# ---------------------------------------------------------------------------
# Expiry, purge and clearing
# ---------------------------------------------------------------------------
#
# A testing volume's testing_expires_at is its last capture plus the term
# (the testing settings' expiry_days, app.core.unit_mode), stored as naive UTC, as the unit's
# settings and the outbox store their times. It is set when the volume is
# created (POST /volumes/), and at every capture event or upload into
# it (app.core.capture_naming.take_filename_index, which every path that
# adds an image passes through, under the volume's row lock), on the volume
# and on every ancestor. A new term shifts every stored date by the
# difference, in the change's transaction (change).
#
# A purge (purge_volume) takes the rows it removes with FOR UPDATE SKIP
# LOCKED (_lock_free): the volume and its sub-volumes, as a capture takes
# its volume (app.core.volume_stem.locked_volume_query), and their records,
# as a retake or an upload takes its record. A row a capture holds is not
# waited for: the purge leaves the whole volume for a later round. A
# capture that arrives while a purge holds the rows waits for the purge's
# commit, then finds no volume: 404. The files go first, then the rows in
# one transaction: a crash between the two leaves every row, so the next
# run finds the volume again and completes it, and a crash during the
# files leaves rows that name files already gone, which the next run
# removes the same way. The reverse order would leave, after a crash,
# directories that no row names, which nothing would find again.



class NotTestingWork(RuntimeError):
    """A purge asked to remove something that is not testing work. Nothing is removed."""


def _now() -> _datetime:
    return _datetime.now(_timezone.utc).replace(tzinfo=None)


def _naive(value: Optional[_datetime]) -> Optional[_datetime]:
    if value is not None and value.tzinfo is not None:
        return value.astimezone(_timezone.utc).replace(tzinfo=None)
    return value


def refuse_real_work(volume) -> None:
    """NotTestingWork unless `volume` is a testing volume whose stem lies in the testing namespace.

    Read from the row and its stem both, so neither alone lets a purge
    reach a real volume. Raised, never asserted, so no interpreter flag
    removes it.
    """
    stem = getattr(volume, "filename_stem", None)
    if volume is None or getattr(volume, "testing", None) is not True or not isinstance(stem, str) \
            or not stem.startswith(TESTING_PREFIX):
        raise NotTestingWork(f"volume {getattr(volume, 'id', None)} is not testing work; nothing is removed")


def _refuse_real_project(project) -> None:
    name = getattr(project, "name", None)
    if project is None or getattr(project, "testing", None) is not True or not isinstance(name, str) \
            or not name.startswith(TESTING_PROJECT_PREFIX):
        raise NotTestingWork(f"project {getattr(project, 'id', None)} is not testing work; nothing is removed")


def effective_expiry(volume, term: _timedelta) -> _datetime:
    """When a testing volume is due to be removed: its testing_expires_at, or with none, its creation plus `term`.

    Both are read as naive UTC: an aware value is converted to UTC, and a
    naive one, as SQLite and a PostgreSQL `timestamp` column return it, is
    taken to be UTC already.
    """
    when = _naive(volume.testing_expires_at)
    if when is not None:
        return when
    return _naive(volume.created_at) + term


def refuse_volume_being_removed(volume) -> None:
    """HTTPException 404 `not_found` for a testing volume a purge has marked (REMOVING_AT): it is going."""
    from fastapi import HTTPException

    if volume is not None and volume.testing and _naive(volume.testing_expires_at) == REMOVING_AT:
        raise HTTPException(status_code=404, detail=not_found_detail())


def refuse_joining_a_marked_tree(db: Session, parent_id) -> None:
    """HTTPException 404 `not_found` when `parent_id`, or any of its ancestors, is a volume a purge has marked.

    Called where POST /volumes/ and PATCH /volumes/{id} hold the
    parent's row, so nothing joins a tree that is being removed.
    """
    from fastapi import HTTPException
    from app.models.volume import Volume

    seen = set()
    current = parent_id
    while current is not None and current not in seen:
        seen.add(current)
        row = db.query(Volume.testing, Volume.testing_expires_at, Volume.parent_volume_id).filter(
            Volume.id == current).first()
        if row is None:
            return
        if row.testing and _naive(row.testing_expires_at) == REMOVING_AT:
            raise HTTPException(status_code=404, detail=not_found_detail())
        current = row.parent_volume_id


def refuse_record_without_volume(volume_id) -> None:
    """HTTPException 400 `testing_record_needs_volume` when a testing account's record would be in no volume."""
    from fastapi import HTTPException

    if volume_id is None:
        raise HTTPException(status_code=400, detail={"code": TESTING_RECORD_NEEDS_VOLUME,
                                                     "message": TESTING_RECORD_NEEDS_VOLUME_MESSAGE})


def expires_at(db: Session, now: Optional[_datetime] = None) -> _datetime:
    """`now` (the present when not given) plus the term, as testing_expires_at stores it."""
    from app.core import unit_mode

    return (_naive(now) or _now()) + _timedelta(days=unit_mode.testing_settings(db).expiry_days)


def refresh_expiry(db: Session, volume_id: Optional[int]) -> None:
    """A capture into `volume_id`: its testing_expires_at and every ancestor's set to now plus the term.

    Nothing for a real volume. Added to the caller's transaction; the
    caller holds the volume's row lock, and the ancestors' rows are taken
    by the update. A volume a purge has marked (REMOVING_AT) keeps its mark.
    """
    from sqlalchemy import or_
    from app.models.volume import Volume

    if volume_id is None:
        return
    row = db.query(Volume.testing, Volume.parent_volume_id).filter(
        Volume.id == volume_id).first()
    if row is None or not row.testing:
        return
    ids, parent, seen = [volume_id], row.parent_volume_id, {volume_id}
    while parent is not None and parent not in seen:
        seen.add(parent)
        ids.append(parent)
        parent = db.query(Volume.parent_volume_id).filter(Volume.id == parent).scalar()
    db.query(Volume).filter(
        Volume.id.in_(ids), Volume.testing.is_(True),
        or_(Volume.testing_expires_at.is_(None), Volume.testing_expires_at != REMOVING_AT),
    ).update({Volume.testing_expires_at: expires_at(db)}, synchronize_session=False)



def _lock_query(db: Session, model, ids):
    """The rows of `model` with these ids, FOR UPDATE SKIP LOCKED: a row another transaction holds is left out."""
    return db.query(model.id).filter(model.id.in_(list(ids))).with_for_update(skip_locked=True)


def _lock_free(db: Session, model, ids) -> set:
    """The ids of `ids` whose rows this transaction now holds; those another transaction holds are missing."""
    ids = list(ids)
    if not ids:
        return set()
    return {row[0] for row in _lock_query(db, model, ids).all()}


def _subtree(db: Session, volume_id: int) -> list:
    """The volume's id and every descendant's, the volume first."""
    from app.models.volume import Volume

    found, frontier = [volume_id], [volume_id]
    while frontier:
        children = [i for (i,) in db.query(Volume.id).filter(
            Volume.parent_volume_id.in_(frontier)).all() if i not in found]
        found.extend(children)
        frontier = children
    return found


def _purge_hook(stage: str, db: Session, ids) -> None:
    """Called by purge_volume at "before_lock" (its first read of the tree done) and "after_mark" (the mark committed). Does nothing."""


# How many times a lock pass reads the tree again before purge_volume leaves it for a later run.
MAX_LOCK_ROUNDS = 5


def _lock_tree(db: Session, root_id: int, stage: Optional[str]):
    """Lock a volume's tree and its records; (volume ids, record ids) read and locked in one pass, or None.

    The tree is read, locked (SKIP LOCKED), and read again under the locks;
    a tree that changed in between is locked again with its new set, up to
    MAX_LOCK_ROUNDS times. None, after a rollback, when a row is held or the
    tree keeps changing. A record is added to a volume only under that
    volume's row (app.core.record_sequence, the capture paths), so the
    records read once the volumes are held are all of them.
    """
    from app.models.volume import Volume
    from app.models.record import Record

    ids = _subtree(db, root_id)
    if stage is not None:
        _purge_hook(stage, db, ids)
    for _ in range(MAX_LOCK_ROUNDS):
        if _lock_free(db, Volume, ids) != set(ids):
            db.rollback()
            return None
        again = _subtree(db, root_id)
        if set(again) != set(ids):
            ids = again
            continue
        record_ids = [i for (i,) in db.query(Record.id).filter(Record.volume_id.in_(ids)).all()]
        if _lock_free(db, Record, record_ids) != set(record_ids):
            db.rollback()
            return None
        return ids, record_ids
    db.rollback()
    return None


def _outside_child(db: Session, ids) -> bool:
    """Whether a volume outside `ids` has its parent inside them: deleting `ids` would cascade to it."""
    from app.models.volume import Volume

    ids = list(ids)
    return db.query(Volume.id).filter(
        Volume.parent_volume_id.in_(ids), Volume.id.notin_(ids)).first() is not None
