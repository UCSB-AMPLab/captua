"""The records of a volume that Fisqua has published, and the refusals that protect them.

Contract 1.2 §9.2, as amended 2026-12-21: a Fisqua admin can ask for a
retake on a published volume, and the newer manifest the unit then sends
must still hold every published opening, in the same order. A retaken
opening arrives under the same record id, and a missing one as a new record.

A record is published when the manifest recorded in
fisqua_status.published_manifest_id (set by the status poll,
app.core.fisqua_outbox_status) lists its id: the `captuaRecordId` of an entry
in `volumes[0].records` of the manifest stored on that fisqua_outbox row, as
app.core.capture_manifest writes it. For every role, admins included:

- DELETE /records/{id} of a published record is refused with 409 and
  PUBLISHED_DELETE_DETAIL (app.api.records_crud.delete_record).
- PATCH /records/images/{id} that changes an image's role, with
  PUBLISHED_ROLE_DETAIL, and POST /records/{id}/images, with
  PUBLISHED_UPLOAD_DETAIL (app.api.records_images): Fisqua refuses a
  handover in which a published record's set of page roles changed. A
  capture into the record (a retake, or a capture into a missing page) is
  the way to change its pages.
- POST /records/{id}/missing-page, with PUBLISHED_MISSING_PAGE_DETAIL
  (app.api.records_status.mark_record_missing_page): it supersedes a
  published page. Fisqua's own missing_page decision
  (app.core.fisqua_decisions) is not refused.
- POST /volumes/{id}/exchange-pages on a volume with a published delivery,
  with {code: PUBLISHED_EXCHANGE_CODE, message: PUBLISHED_EXCHANGE_MESSAGE}
  (app.core.page_exchange.current_refusal).
- PATCH /volumes/{id}/records/reorder that changes the relative order of the
  published records is refused with 409 and PUBLISHED_REORDER_DETAIL
  (app.api.volumes_records.set_record_order). New records may go anywhere
  between them.

Inserting after a record (app.core.record_sequence.insert_after) and
renumbering keep the listing order, so they keep the published records'
relative order and are not refused.

Tests: python -m pytest tests/unit/test_fisqua_published.py

Version: 0.5.1
"""

from typing import List

from sqlalchemy.orm import Session

PUBLISHED_DELETE_DETAIL = (
    "Cannot delete a record that Fisqua has published: every later manifest of its volume must still hold it.")
PUBLISHED_REORDER_DETAIL = (
    "Cannot change the order of records that Fisqua has published. New records can go anywhere between them.")
PUBLISHED_MOVE_DETAIL = (
    "Cannot move a record that Fisqua has published out of its volume: every later manifest of the volume "
    "must still hold it.")
PUBLISHED_ROLE_DETAIL = (
    "Fisqua has published this record, so Captua cannot change an image's page role. To change a page, "
    "capture the record again.")
PUBLISHED_UPLOAD_DETAIL = (
    "Fisqua has published this record, so Captua cannot add an image to it. To change a page, capture the "
    "record again.")
PUBLISHED_MISSING_PAGE_DETAIL = (
    "Fisqua has published this record, so Captua cannot mark one of its pages missing. To change a page, "
    "capture the record again.")
# A refusal of page_exchange, in its {code, message} shape.
PUBLISHED_EXCHANGE_CODE = "volume_published"
PUBLISHED_EXCHANGE_MESSAGE = (
    "Fisqua has published this volume, so Captua cannot exchange its pages. To change a page, capture the "
    "record again.")
PUBLISHED_IMAGE_DELETE_DETAIL = (
    "Cannot delete an image of a record that Fisqua has published. To replace an image, capture the record again.")


def published_record_ids(db: Session, volume_id: int) -> List[int]:
    """The ids of the volume's published records, in the published manifest's order; [] when none was published.

    Reads only the volume's status row and the one outbox row whose manifest
    was published. A record entry without an integer captuaRecordId is
    skipped.
    """
    from app.models.fisqua import FisquaOutbox, FisquaStatus

    manifest_id = (db.query(FisquaStatus.published_manifest_id)
                   .filter(FisquaStatus.volume_id == volume_id).scalar())
    if not manifest_id:
        return []
    manifest = (db.query(FisquaOutbox.manifest)
                .filter(FisquaOutbox.volume_id == volume_id, FisquaOutbox.manifest_id == manifest_id)
                .scalar())
    return _manifest_record_ids(manifest)


def _manifest_record_ids(manifest) -> List[int]:
    if not isinstance(manifest, dict):
        return []
    volumes = manifest.get("volumes")
    if not isinstance(volumes, list) or not volumes or not isinstance(volumes[0], dict):
        return []
    records = volumes[0].get("records")
    ids = []
    for entry in records if isinstance(records, list) else []:
        rid = entry.get("captuaRecordId") if isinstance(entry, dict) else None
        if isinstance(rid, int) and not isinstance(rid, bool):
            ids.append(rid)
    return ids


def volume_has_published_delivery(db: Session, volume_id: int) -> bool:
    """Whether Fisqua has published a delivery of the volume (fisqua_status.published_manifest_id set)."""
    from app.models.fisqua import FisquaStatus

    return bool(db.query(FisquaStatus.published_manifest_id)
                .filter(FisquaStatus.volume_id == volume_id).scalar())


def is_published(db: Session, record) -> bool:
    """Whether the record is listed in its volume's published manifest."""
    if record.volume_id is None:
        return False
    return record.id in published_record_ids(db, record.volume_id)


def refuse_published_move(db: Session, record) -> None:
    """409 with PUBLISHED_MOVE_DETAIL when the record is published in its current volume; for a move out of it."""
    from fastapi import HTTPException

    if is_published(db, record):
        raise HTTPException(status_code=409, detail=PUBLISHED_MOVE_DETAIL)


def keeps_published_order(published_ids: List[int], ordered_ids: List[int]) -> bool:
    """Whether `ordered_ids` holds the published records it names in the published manifest's order.

    The published manifest's order is the one Fisqua holds the volume's
    published openings in (§9.2). Records not published may sit anywhere. A
    published id that is not in `ordered_ids` is left out of the comparison.
    """
    rank = {rid: n for n, rid in enumerate(published_ids)}
    seen = [rank[rid] for rid in ordered_ids if rid in rank]
    return seen == sorted(seen)
