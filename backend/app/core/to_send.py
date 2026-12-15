"""A record to send: the records sending a volume to review moves to `in_review`.

One definition, read by sending (app.api.volumes.promote_volume), by the
Overview's list of volumes with records to send (list_volumes_to_send) and
by the freeing rule (app.core.offsite_free._to_send_clause), so the three
cannot differ.

A record to send is `captured`, not pending (app.core.recapture_turn: not
an open missing record and not a record prepared for a retake) and not a
record with no image. A record with no image is `captured`, has no current
image and no missing side (records.missing_side). Sending leaves it
`captured` and sends the volume's other records, and the send answers how
many it left out (NEH-463). It is not pending: it does not count for the
recapture turn. It holds no file, so freeing has nothing of it to protect,
and the capture manifest leaves it out (app.core.capture_manifest). A
placeholder (missing_side "both", no image) is a missing record, not a
record with no image.

to_send_clause and no_image_clause are the SQL forms; is_to_send and
has_no_image test a loaded record the same way.
"""
from sqlalchemy import and_, exists, not_

from app.core.recapture_turn import pending_clause, record_is_pending
from app.models.record import Record, RecordImage


def no_image_clause(record=Record):
    """SQL for "this record is captured with no current image and no missing side"; `record` may be an alias."""
    return and_(
        record.status == "captured",
        record.missing_side.is_(None),
        not_(exists().where(RecordImage.record_id == record.id, RecordImage.is_current.is_(True))),
    )


def to_send_clause(record=Record):
    """SQL for "sending to review would send this record"; `record` may be an alias of Record."""
    return and_(record.status == "captured", not_(pending_clause(record)), not_(no_image_clause(record)))


def has_no_image(rec: Record) -> bool:
    """The same test as no_image_clause, on a loaded record."""
    return (rec.status == "captured" and rec.missing_side is None
            and not any(img.is_current for img in rec.images))


def is_to_send(rec: Record) -> bool:
    """The same test as to_send_clause, on a loaded record."""
    return rec.status == "captured" and not record_is_pending(rec) and not has_no_image(rec)
