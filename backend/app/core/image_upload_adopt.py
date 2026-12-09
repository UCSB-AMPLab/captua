"""Adoption of objects already in the bucket as the keys of local images: by
listing a prefix and matching SHA1s (adopt_objects), and from a rename map
of contract 1.1 (adopt_rename_map, load_rename_map). Run through
`python -m app.core.image_upload adopt` and `adopt-map`.

Its tests are in backend/tests/unit (test_image_upload.py and the others that import
app.core.image_upload or this module); run them with pytest from backend/.

Version: 0.5.0
"""

import json
import logging
import re
from pathlib import Path
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import config
from app.core.fisqua_contract import F_CAPTUA_VOLUME_ID
from app.core.catalogue_backup import lsjson_rows, row_sha1
from app.core.paths import CAPTURES_DIR, PREVIEWS_DIR, is_raw_suffix, preview_sidecar_of
from app.core.image_upload_keys import (
    ADOPT_ACTION, configured_tenant, ImageUploadMisconfigured, local_file, pending_work, remote_path, stable_sha1,
    Work,
)
from app.core.image_upload_rows import _claim, _image_state, _ImageMoved, _key_holder, _log, _now, _row_for

logger = logging.getLogger("app.core.image_upload")


# ---------------------------------------------------------------------------
# Adoption of objects already in a bucket
# ---------------------------------------------------------------------------

def adopt_objects(db: Session, prefix: str, *, apply: bool = False) -> dict:
    """Record objects already under `prefix` as the frozen keys of matching local images.

    Lists `prefix` (relative to OFFSITE_REMOTE) recursively. Each uploadable
    object of a stemmed volume that has no row yet is hashed; when exactly one
    listed object carries its SHA1, that object's key is recorded as its key,
    verified, with no upload. Two or more listed objects with the SHA1, two
    local objects matching one listed object, or a key another row already
    holds are reported and nothing is recorded for them. Each row is written
    through _claim, so an image whose record moved, or whose file changed,
    after it was hashed is reported under `changed` and not adopted. Nothing is uploaded
    and nothing at the destination changes.

    Without `apply` nothing is written either: the report says what would be
    recorded. Raises VerificationUnavailable if the listing does not answer.
    """
    from app.models.offsite_object import OffsiteObject

    prefix = prefix.strip().strip("/")
    if not prefix:
        raise ValueError("a prefix is required")
    if not config.settings.OFFSITE_REMOTE.strip():
        raise ValueError("CAPTUA_OFFSITE_REMOTE is not configured")

    listed = lsjson_rows(remote_path(prefix) + "/", recursive=True)
    by_sha1, no_sha1 = _listed_by_sha1(prefix, listed)

    held_keys = {k for (k,) in db.query(OffsiteObject.object_key).all()}

    report = {"prefix": prefix, "listed": len(listed), "listed_without_sha1": no_sha1,
              "adopted": [], "ambiguous_remote": [], "ambiguous_local": [],
              "key_already_held": [], "changed": [], "unmatched": 0, "unreadable": [],
              "applied": apply}

    candidates = {}  # key -> list of (image_id, kind, path, sha1, state)
    for item in pending_work(db):
        _match_local_object(db, item, by_sha1, held_keys, report, candidates)

    for key, owners in sorted(candidates.items()):
        if len(owners) > 1:
            report["ambiguous_local"].append(
                {"key": key, "images": [{"image_id": i, "kind": k, "local_path": str(p)}
                                        for i, k, p, _, _ in owners]})
            continue
        _adopt_candidate(db, key, owners[0], apply, report)

    if apply:
        _log(db, action=ADOPT_ACTION, level="INFO", subject=prefix,
             detail=(f"adopted={len(report['adopted'])} ambiguous_remote={len(report['ambiguous_remote'])} "
                     f"ambiguous_local={len(report['ambiguous_local'])} "
                     f"key_already_held={len(report['key_already_held'])} "
                     f"changed={len(report['changed'])} unmatched={report['unmatched']}"))
    return report


def _listed_by_sha1(prefix: str, listed: list) -> tuple:
    """({sha1: [key]}, [key listed without a SHA1]) of the listed files under `prefix`; directories are left out."""
    by_sha1: dict = {}
    no_sha1 = []
    for row in listed:
        if row.get("IsDir"):
            continue
        key = f"{prefix}/{row.get('Path')}"
        sha1 = row_sha1(row)
        if sha1 is None:
            no_sha1.append(key)
        else:
            by_sha1.setdefault(sha1, []).append(key)
    return by_sha1, no_sha1


def _sha1_in_place(db: Session, image_id: int, path: Path, state: tuple) -> Optional[str]:
    """The SHA1 of the file at `path`, or None unless it was read whole as one inode and the image's row still reads `state`.

    For the adoption commands, which run in a process of their own, outside
    the backend's read hold: the file is identified by its inode on both
    sides of the hash and the row must still name it afterwards, since a
    move, a rename or a delete in between makes the digest someone else's.
    """
    try:
        before = path.stat()
        sha1 = stable_sha1(path)
        after = path.stat()
    except OSError:
        sha1 = None
    if (sha1 is None or (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino)
            or _image_state(db, image_id) != state):
        return None
    return sha1


def _match_local_object(db: Session, item: Work, by_sha1: dict, held_keys: set, report: dict,
                        candidates: dict) -> None:
    """Hash one pending object with no row and match it to the listing (adopt_objects).

    An object with no local file is passed over; one that cannot be hashed
    in place is `unreadable`; then it is unmatched, matched by more than one
    listed key (`ambiguous_remote`), matched by a key another row holds
    (`key_already_held`), or added to `candidates` under its one key.
    """
    if _row_for(db, item.image_id, item.kind) is not None:
        return  # has a key already: an upload in progress, or refused
    state = _image_state(db, item.image_id)
    path = local_file(item.kind, state.file_path) if state else None
    if path is None or not path.is_file():
        return
    sha1 = _sha1_in_place(db, item.image_id, path, state)
    if sha1 is None:
        report["unreadable"].append(str(path))
        return
    matches = by_sha1.get(sha1, [])
    if not matches:
        report["unmatched"] += 1
    elif len(matches) > 1:
        report["ambiguous_remote"].append(
            {"image_id": item.image_id, "kind": item.kind, "local_path": str(path),
             "sha1": sha1, "keys": sorted(matches)})
    elif matches[0] in held_keys:
        report["key_already_held"].append(
            {"image_id": item.image_id, "kind": item.kind, "local_path": str(path),
             "key": matches[0]})
    else:
        candidates.setdefault(matches[0], []).append((item.image_id, item.kind, path, sha1, state))


def _adopt_candidate(db: Session, key: str, owner: tuple, apply: bool, report: dict) -> None:
    """Report, and with `apply` record, the one local object a listed key matches (adopt_objects)."""
    image_id, kind, path, sha1, state = owner
    entry = {"image_id": image_id, "kind": kind, "local_path": str(path), "key": key, "sha1": sha1}
    if apply:
        # Through _claim, as the uploader's rows: under the record's lock,
        # and only if the image is still where it was when it was hashed.
        # Hashing the other candidates can take a long time, and a move in
        # that window would otherwise freeze this volume's key against a
        # record that has left it.
        try:
            _claim(db, None, Work(image_id, kind, state.filename_stem, state.file_path),
                   key, state, local_sha1=sha1, verified_at=_now())
        except _ImageMoved:
            report["changed"].append(entry)
            return
        except IntegrityError as exc:
            db.rollback()
            entry["error"] = str(exc.orig)[:200]
            report["key_already_held"].append(entry)
            return
    report["adopted"].append(entry)


# ---------------------------------------------------------------------------
# Adoption from a rename map (contract 1.1, kind "rename-map")
# ---------------------------------------------------------------------------

RENAME_MAP_CONTRACT = "fisqua-captua-exchange"
RENAME_MAP_VERSION = "1.1"
RENAME_MAP_KIND = "rename-map"
_SHA1_PATTERN = re.compile(r"^[0-9a-fA-F]{40}$")
_LAYOUT_DIR = {"capture": CAPTURES_DIR, "preview": PREVIEWS_DIR}


def _remote_bucket() -> str:
    """The bucket CAPTUA_OFFSITE_REMOTE addresses, which must be the whole of its path.

    A remote of the form `<name>:<bucket>`: keys recorded relative to it are
    then the bucket's own keys, which is what a rename map gives. A remote
    with no bucket after the colon (an alias, say) or a path inside the
    bucket makes the keys mean something else, so it is refused rather than
    guessed at.
    """
    remote = config.settings.OFFSITE_REMOTE.strip()
    if not remote:
        raise ValueError("CAPTUA_OFFSITE_REMOTE is not configured")
    name, colon, path = remote.rpartition(":")
    bucket = path.strip("/")
    if not colon or not name or not bucket or "/" in bucket:
        raise ValueError(
            f"CAPTUA_OFFSITE_REMOTE={remote!r} does not name a bucket as <remote>:<bucket>, "
            "so the map's bucket keys cannot be checked against it"
        )
    return bucket


def _map_key(root: str, destination_key) -> Optional[str]:
    """`<root><destinationKey>`, or None when the destination key is not a plain relative path."""
    if not isinstance(destination_key, str) or not destination_key or destination_key.startswith("/"):
        return None
    if "\\" in destination_key or any(seg in ("", ".", "..") for seg in destination_key.split("/")):
        return None
    return f"{root}{destination_key}"


def _map_entry_fields(entry) -> Optional[dict]:
    """The fields of a rename-map entry adoption reads, or None when one is missing or of the wrong type."""
    if not isinstance(entry, dict):
        return None
    image_id, record_id = entry.get("imageId"), entry.get("recordId")
    kind, name, sha1 = entry.get("kind"), entry.get("originalFilename"), entry.get("sha1")
    size, capture_id = entry.get("bytes"), entry.get("captureId")
    if (not isinstance(image_id, int) or isinstance(image_id, bool)
            or not isinstance(record_id, int) or isinstance(record_id, bool)
            or not isinstance(kind, str) or kind not in _LAYOUT_DIR
            or not isinstance(name, str) or not name
            or not isinstance(sha1, str) or not _SHA1_PATTERN.match(sha1)
            or (size is not None and (not isinstance(size, int) or isinstance(size, bool)))
            or (capture_id is not None and not isinstance(capture_id, str))):
        return None
    return {"image_id": image_id, "record_id": record_id, "kind": kind, "name": name,
            "sha1": sha1.lower(), "bytes": size, "capture_id": capture_id}


def _read_rename_map_header(db: Session, rename_map) -> tuple:
    """(volume, tenant, root, key prefix) for a rename map this unit may adopt from. Raises ValueError.

    Checked in this order: the map's shape and contract
    (_check_rename_map_shape), its volume (_rename_map_volume), its
    destination bucket against CAPTUA_OFFSITE_REMOTE, its destination root
    (_rename_map_root), and that root's tenant against this unit's.
    """
    map_volume, destination = _check_rename_map_shape(rename_map)
    stem = map_volume.get("stem")
    volume = _rename_map_volume(db, map_volume)

    bucket = _remote_bucket()
    if destination.get("bucket") != bucket:
        raise ValueError(
            f"the map's destination bucket is {destination.get('bucket')!r}, but CAPTUA_OFFSITE_REMOTE "
            f"addresses the bucket {bucket!r}; nothing is listed or recorded"
        )
    root = _rename_map_root(destination.get("root"))
    try:
        tenant = configured_tenant()
    except ImageUploadMisconfigured as exc:
        raise ValueError(str(exc)) from exc
    if tenant is None:
        raise ValueError("CAPTUA_OFFSITE_TENANT is not configured, so nothing can be listed")
    map_tenant = root.split("/", 1)[0]
    if map_tenant != tenant:
        # The appliance key lists only under its tenant's prefix, and so do
        # mark-freed and the received indicator.
        raise ValueError(
            f"the map's destination root {root!r} is under the tenant {map_tenant!r}, "
            f"not this unit's tenant {tenant!r}"
        )
    return volume, tenant, root, f"{tenant}/{stem}/"


def _check_rename_map_shape(rename_map) -> tuple:
    """(volume, destination) of a JSON object with contract 1.1's rename-map header and a list of entries. Raises ValueError."""
    if not isinstance(rename_map, dict):
        raise ValueError("the rename map is not a JSON object")
    for name, expected in (("contract", RENAME_MAP_CONTRACT), ("version", RENAME_MAP_VERSION),
                           ("kind", RENAME_MAP_KIND)):
        if rename_map.get(name) != expected:
            raise ValueError(f"the map's {name} is {rename_map.get(name)!r}, not {expected!r}")
    volume, destination = rename_map.get("volume"), rename_map.get("destination")
    if not isinstance(volume, dict) or not isinstance(destination, dict):
        raise ValueError("the map has no volume or no destination")
    if not isinstance(rename_map.get("entries"), list):
        raise ValueError("the map's entries are not a list")
    return volume, destination


def _rename_map_volume(db: Session, map_volume: dict):
    """The volume on this unit with the map's captuaCollectionId and stem. Raises ValueError, rolling back the read."""
    from app.models.volume import Volume

    stem, volume_id = map_volume.get("stem"), map_volume.get(F_CAPTUA_VOLUME_ID)
    volume = None
    if isinstance(volume_id, int) and not isinstance(volume_id, bool):
        volume = db.query(Volume).filter(Volume.id == volume_id).one_or_none()
    if volume is None or not stem or volume.filename_stem != stem:
        db.rollback()
        raise ValueError(f"no volume on this unit has id {volume_id!r} and the file name stem {stem!r}")
    return volume


def _rename_map_root(raw_root) -> str:
    """The map's destination root as a key prefix ending in `/`. Raises ValueError for one that is not."""
    root = raw_root.strip().strip("/") if isinstance(raw_root, str) else ""
    if not root or any(seg in ("", ".", "..") for seg in root.split("/")):
        raise ValueError(f"the map's destination root {raw_root!r} is not a key prefix")
    return root + "/"


def adopt_rename_map(db: Session, rename_map: dict, *, apply: bool = False) -> dict:
    """Record the objects a rename map names as the frozen keys of its images, verified, with no upload.

    A rename map (contract 1.1, kind "rename-map") lists, for one volume, the
    key each capture and preview was copied to in the destination bucket. It
    lets this unit record a row for an image whose file is absent from the
    card, which adopt_objects cannot match: mark-freed then needs that row.

    The map is refused whole (ValueError, nothing listed or written) when its
    header is not contract 1.1's rename map, when its volume is not one on
    this unit with that id and stem, when CAPTUA_OFFSITE_REMOTE does not address
    exactly the map's destination bucket, or when the destination root is
    not under this unit's tenant.

    Each entry is recorded at `<root><destinationKey>` only when all of
    these hold, and is otherwise reported under `refused` with its reason:

    * the key is `<tenant>/<stem>/captures/<name>` for a capture, or
      `.../previews/<name>` for a preview (key_outside_volume);
    * no other entry names the same image and kind, or the same key
      (duplicate_entry);
    * the image exists (image_not_found), belongs to the entry's record
      (record_differs), whose volume is the map's (not_in_volume), has the
      entry's capture id when the entry gives one (capture_differs), and its
      file name is the entry's originalFilename: the master's name for a
      capture, its preview's for a preview (filename_differs);
    * the image has no row for that kind (already_recorded at the same key,
      key_differs at another) and no other row holds the key
      (key_already_held);
    * a fresh listing shows the key with the entry's sha1 (not_in_bucket,
      listed_without_sha1, bucket_sha1_differs) and, where the listing gives
      a size and the entry bytes, that size (bucket_size_differs);
    * the local file, when present, has the entry's sha1 (local_sha1_differs;
      unreadable when it changed while it was read).

    Each row is written through _claim, as adopt_objects writes its rows, so
    an image that moved or whose row changed after it was checked is
    reported under `changed`. Nothing is uploaded, deleted, or changed in
    the bucket. Without `apply` nothing is written. Raises
    VerificationUnavailable when a listing does not answer.
    """
    from app.core.offsite_free import _listings

    volume, tenant, root, prefix = _read_rename_map_header(db, rename_map)
    stem, volume_id = volume.filename_stem, volume.id
    db.commit()

    report = {"map_id": rename_map.get("id"), "filename_stem": stem, "volume_id": volume_id,
              "key_prefix": prefix, "entries": len(rename_map["entries"]), "applied": apply,
              "adopted": [], "adopted_present": 0, "adopted_absent": 0,
              "already_recorded": [], "refused": [], "refused_counts": {}}

    # Shape and keys first, so that duplicates are counted among entries that can be read.
    readable = _readable_map_entries(rename_map["entries"], root, prefix, report)
    checked = []  # (index, fields, key, state)
    for index, fields, key in _without_duplicates(readable, report):
        state = _check_map_entry(db, index, fields, key, volume_id, stem, report)
        if state is not None:
            checked.append((index, fields, key, state))
    db.commit()  # no transaction stays open through the listing and the hashing

    listed = _listings(key for _, _, key, _ in checked) if checked else {}
    for index, fields, key, state in checked:
        _adopt_map_entry(db, index, fields, key, state, listed.get(key), stem, apply, report)

    report["refused"].sort(key=lambda r: r["index"])
    for refusal in report["refused"]:
        counts = report["refused_counts"]
        counts[refusal["reason"]] = counts.get(refusal["reason"], 0) + 1

    if apply:
        reasons = " ".join(f"{k}={v}" for k, v in sorted(report["refused_counts"].items()))
        _log(db, action=ADOPT_ACTION, level="WARN" if report["refused"] else "INFO", subject=stem,
             detail=(f"rename-map {report['map_id']}: adopted={len(report['adopted'])} "
                     f"absent={report['adopted_absent']} present={report['adopted_present']} "
                     f"already_recorded={len(report['already_recorded'])} "
                     f"refused={len(report['refused'])}" + (f" ({reasons})" if reasons else "")))
    return report


def _refuse_map_entry(report: dict, index: int, reason: str, fields=None, key=None, **extra) -> None:
    """Add a refused entry of a rename map to `report`, with its image and kind when they could be read."""
    report["refused"].append({"index": index,
                              "image_id": fields["image_id"] if fields else None,
                              "kind": fields["kind"] if fields else None,
                              "key": key, "reason": reason, **extra})


def _readable_map_entries(entries: list, root: str, prefix: str, report: dict) -> list:
    """[(index, fields, key)] of the entries that can be read and whose key is in the volume's layout.

    The others are refused: `malformed_entry`, with the entry's own values
    as given so the operator can find it, or `key_outside_volume`.
    """
    readable = []
    for index, entry in enumerate(entries):
        fields = _map_entry_fields(entry)
        if fields is None:
            given = entry if isinstance(entry, dict) else {}
            _refuse_map_entry(report, index, "malformed_entry",
                              {"image_id": given.get("imageId"), "kind": given.get("kind")},
                              key=given.get("destinationKey"))
            continue
        key = _map_key(root, entry.get("destinationKey"))
        parent, _, name = key.rpartition("/") if key else ("", "", "")
        if key is None or parent != f"{prefix}{_LAYOUT_DIR[fields['kind']]}" or not name:
            _refuse_map_entry(report, index, "key_outside_volume", fields, key=key or entry.get("destinationKey"))
            continue
        readable.append((index, fields, key))
    return readable


def _without_duplicates(readable: list, report: dict) -> list:
    """The readable entries whose image and kind, and whose key, no other readable entry names; the rest are refused (`duplicate_entry`)."""
    seen_objects: dict = {}
    seen_keys: dict = {}
    for _, fields, key in readable:
        obj = (fields["image_id"], fields["kind"])
        seen_objects[obj] = seen_objects.get(obj, 0) + 1
        seen_keys[key] = seen_keys.get(key, 0) + 1
    out = []
    for index, fields, key in readable:
        if seen_objects[(fields["image_id"], fields["kind"])] > 1 or seen_keys[key] > 1:
            _refuse_map_entry(report, index, "duplicate_entry", fields, key=key)
            continue
        out.append((index, fields, key))
    return out


def _check_map_entry(db: Session, index: int, fields: dict, key: str, volume_id: int, stem: str,
                     report: dict) -> Optional[tuple]:
    """The image's state when the entry may be listed, or None once it is refused or reported already recorded.

    Checked against the image as committed now, in the order the
    adopt_rename_map docstring lists them.
    """
    from app.models.record import RecordImage

    image_id, kind = fields["image_id"], fields["kind"]
    state = _image_state(db, image_id)
    record_id = db.query(RecordImage.record_id).filter(RecordImage.id == image_id).scalar()
    refusal = _map_entry_image_refusal(fields, state, record_id, volume_id, stem)
    if refusal is not None:
        reason, extra = refusal
        _refuse_map_entry(report, index, reason, fields, key=key, **extra)
        return None
    row = _row_for(db, image_id, kind)
    if row is not None:
        if row.object_key == key:
            report["already_recorded"].append({"index": index, "image_id": image_id, "kind": kind,
                                               "key": key, "verified": row.verified_at is not None})
        else:
            _refuse_map_entry(report, index, "key_differs", fields, key=key, recorded_key=row.object_key)
        return None
    holder = _key_holder(db, key)
    if holder is not None:
        _refuse_map_entry(report, index, "key_already_held", fields, key=key, held_by_image_id=holder.record_image_id)
        return None
    return state


def _map_entry_image_refusal(fields: dict, state, record_id, volume_id: int, stem: str) -> Optional[tuple]:
    """(reason, extra fields) when the entry's image is not the one it describes, or None.

    image_not_found, record_differs, not_in_volume, capture_differs, and
    filename_differs (the master's name for a capture, its preview's for a
    preview).
    """
    if state is None:
        return "image_not_found", {}
    if record_id != fields["record_id"]:
        return "record_differs", {"record_id": record_id}
    if state.volume_id != volume_id or state.filename_stem != stem:
        return "not_in_volume", {"volume_id": state.volume_id}
    if fields["capture_id"] is not None and fields["capture_id"] != state.capture_id:
        return "capture_differs", {"capture_id": state.capture_id}
    master = Path(state.file_path)
    if fields["kind"] == "capture":
        local_name = master.name
    else:
        local_name = preview_sidecar_of(master).name if is_raw_suffix(master) else None
    if local_name != fields["name"]:
        return "filename_differs", {"local_name": local_name}
    return None


def _map_listing_refusal(fields: dict, info) -> Optional[tuple]:
    """(reason, extra fields) when the listing does not show the entry's key with its sha1 and size, or None."""
    sha1 = fields["sha1"]
    if info is None or not info.present:
        return "not_in_bucket", {}
    if info.sha1 is None:
        return "listed_without_sha1", {}
    if info.sha1 != sha1:
        return "bucket_sha1_differs", {"listed_sha1": info.sha1, "expected_sha1": sha1}
    if fields["bytes"] is not None and info.size is not None and info.size != fields["bytes"]:
        return "bucket_size_differs", {"listed_bytes": info.size, "expected_bytes": fields["bytes"]}
    return None


def _adopt_map_entry(db: Session, index: int, fields: dict, key: str, state: tuple, info, stem: str,
                     apply: bool, report: dict) -> None:
    """Check one listed entry against the listing and the local file, then report it adopted, recording its row with `apply`."""
    image_id, kind, sha1 = fields["image_id"], fields["kind"], fields["sha1"]
    refusal = _map_listing_refusal(fields, info)
    if refusal is not None:
        reason, extra = refusal
        _refuse_map_entry(report, index, reason, fields, key=key, **extra)
        return

    path = local_file(kind, state.file_path)
    local = "absent"
    if path is not None and path.is_file():
        # As in adopt_objects: the file is hashed in place (_sha1_in_place).
        local = "present"
        local_sha1 = _sha1_in_place(db, image_id, path, state)
        db.commit()
        if local_sha1 is None:
            _refuse_map_entry(report, index, "unreadable", fields, key=key, local_path=str(path))
            return
        if local_sha1 != sha1:
            _refuse_map_entry(report, index, "local_sha1_differs", fields, key=key, local_path=str(path),
                              local_sha1=local_sha1, expected_sha1=sha1)
            return

    adopted = {"index": index, "image_id": image_id, "kind": kind, "key": key, "sha1": sha1,
               "bytes": info.size if info.size is not None else fields["bytes"], "local": local,
               "local_path": str(path) if path is not None else state.file_path}
    if apply:
        try:
            _claim(db, None, Work(image_id, kind, stem, state.file_path), key, state,
                   local_sha1=sha1, verified_at=_now())
        except _ImageMoved:
            _refuse_map_entry(report, index, "changed", fields, key=key)
            return
        except IntegrityError as exc:
            db.rollback()
            _refuse_map_entry(report, index, "recorded_meanwhile", fields, key=key, error=str(exc.orig)[:200])
            return
    report["adopted"].append(adopted)
    report[f"adopted_{local}"] += 1


def load_rename_map(path: str) -> dict:
    """The JSON object in the file at `path`. Raises ValueError when it cannot be read or parsed."""
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except OSError as exc:
        raise ValueError(f"cannot read {path}: {exc.strerror or exc}") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"{path} is not JSON: {exc}") from exc
