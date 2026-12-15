"""The /system routes for offsite storage: pairing with Fisqua, the offsite settings and the retired keys.

GET, POST and DELETE /pairing and POST /pairing/renew (NEH-345); GET and
POST /offsite, GET /offsite/template and POST /offsite/import (NEH-341,
app.core.offsite_settings); and GET /offsite/retired-keys (NEH-387,
app.core.offsite_retired). An import reads its stick under the mount base
of app.api.system_storage.

The handlers are registered on the router in app.api.system, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_system_pairing.py tests/unit/test_system_offsite.py
tests/unit/test_offsite_settings.py tests/unit/test_retired_keys_routes.py

Version: 0.5.0
"""

from datetime import datetime
from typing import Literal, Optional

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, SecretStr, StrictBool
from sqlalchemy.orm import Session

from app.api.deps import get_db_dependency
from app.models.user import User
from app.api.system_access import allow_admin
from app.api import system_storage


# ---------------------------------------------------------------------------
# Pairing with Fisqua by a code (NEH-345, contract 1.11 §12)
# ---------------------------------------------------------------------------

class PairingStart(BaseModel):
    unitName: str = ""


_PAIRING_REFUSALS = {
    "mode_not_eligible": "Only a unit in Fisqua mode, or one in offline mode that is not yet linked, can be linked by a code.",
    "busy_capturing": "A capture is in progress; try again when it ends.",
    "offsite_held": "The offsite hold is in place; try again once it is removed.",
    "rclone_missing": "This unit lacks the program that uploads to the bucket; it must be linked by hand.",
    "script_missing": "The unit's provisioning script was not found; the unit must be updated.",
    "script_too_old": "The unit's provisioning script cannot replace its storage credential; the unit must be updated.",
    "not_renewable": "There is no lapsed code to replace.",
    "restart_required": "A link was written or may have been; restart the unit before asking for a new code.",
    "offsite_save_running": "Offsite settings are being saved; try again when that ends.",
    "unit_name": "The unit name must be 1 to 64 characters.",
}


def _pairing_refused(reason: str, status: int = 409) -> HTTPException:
    message = _PAIRING_REFUSALS.get(reason, "This unit cannot ask for a pairing code now.")
    return HTTPException(status_code=status, detail={"code": reason, "message": message})


def get_pairing(
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """The pairing card's state. Admin only. Reading it is the session's heartbeat.

    {state, reason, trouble, retryAfterSeconds, code, expiresInSeconds,
    renewalSecondsLeft, environment, deviceId, deviceIdError, unitName,
    currentTenant, linked: {configured, tenant, environment},
    eligible: {ok, reason}, result: {tenant, environment, at, by} | null,
    restartRequired, lastOutcome}. `restartRequired` is true once a
    provisioning run may have changed this process's settings, until the
    backend restarts (app.core.restart_latch); `lastOutcome` is the final
    state of the last session, or null.
    `state` is `idle` with no session, else the session's
    (app.core.fisqua_pairing). The collect secret, the token and the keys
    are never part of it.
    """
    from app.core import fisqua_pairing_service

    return fisqua_pairing_service.as_api(db)


def start_pairing(
    body: PairingStart,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Ask Fisqua for a code. Admin only. Returns the GET body.

    422 `unit_name` for a name that is not 1 to 64 characters. 409 with
    {code, message} when the unit may not pair now: `mode_not_eligible`,
    `busy_capturing`, `offsite_held`, `rclone_missing`, `script_missing`,
    `script_too_old`, `restart_required`, `offsite_save_running`, `device_id_missing`, `device_id_invalid`,
    `device_id_unreadable`. A session already running is returned as it is.
    """
    from app.core import fisqua_pairing, fisqua_pairing_service

    name = body.unitName
    if not 1 <= len(name) <= 64:
        raise _pairing_refused("unit_name", status=422)
    try:
        fisqua_pairing_service.pairing_registry.begin(name, actor=current_user.username)
    except fisqua_pairing.PairingRefused as exc:
        raise _pairing_refused(exc.reason)
    return fisqua_pairing_service.as_api(db)


def renew_pairing(
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """A new code after `lapsed`, `lost_answer` or `unknown`, with the same unit name. Admin only.

    409 `not_renewable` otherwise, or any refusal of POST /system/pairing.
    """
    from app.core import fisqua_pairing, fisqua_pairing_service

    try:
        fisqua_pairing_service.pairing_registry.renew(actor=current_user.username)
    except fisqua_pairing.PairingRefused as exc:
        raise _pairing_refused(exc.reason)
    return fisqua_pairing_service.as_api(db)


def cancel_pairing(
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Cancel the session, unless it is applying. Admin only. Returns the GET body."""
    from app.core import fisqua_pairing_service

    fisqua_pairing_service.pairing_registry.cancel()
    return fisqua_pairing_service.as_api(db)


# ---------------------------------------------------------------------------
# Offsite settings without a terminal (NEH-341, app.core.offsite_settings)
# ---------------------------------------------------------------------------

class OffsiteForm(BaseModel):
    """The form's five values and whether a different storage key on the unit is to be replaced.

    The key id and the key are SecretStr, so that the model's repr and str hold neither.
    """
    model_config = ConfigDict(extra="forbid")

    bucketName: str
    applicationKeyId: SecretStr
    applicationKey: SecretStr
    tenant: str
    cataloguePublicKey: str
    replace: StrictBool = False


class OffsiteImport(BaseModel):
    """A drive Captua mounted, holding captua-offsite.txt at its top level."""
    model_config = ConfigDict(extra="forbid")

    mountpoint: str
    replace: StrictBool = False


def _offsite_refused(exc) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.detail())


def get_offsite_settings(current_user: User = Depends(allow_admin)):
    """The unit's offsite settings. Admin only. Never the application key.

    {configured, bucketName, tenant, applicationKeyId, cataloguePublicKey,
    restartRequired}: read from this process's settings and the rclone
    config's [b2unit]; `restartRequired` while a provisioning run may have
    changed them (app.core.restart_latch).
    """
    from app.core import offsite_settings

    return offsite_settings.current()


def get_offsite_template(current_user: User = Depends(allow_admin)):
    """The settings file to fill in, as captua-offsite.txt. Admin only. Holds no value."""
    from fastapi.responses import PlainTextResponse
    from app.core import offsite_settings

    return PlainTextResponse(offsite_settings.template_text(), headers={
        "Content-Disposition": f'attachment; filename="{offsite_settings.STICK_FILE}"'})


def save_offsite_settings(
    body: OffsiteForm,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Save the five values typed at the unit. Admin only.

    {outcome: `restarting` | `restart_needed` | `unchanged`, stickFile:
    null} after a verified save; `unchanged` when nothing needed changing
    (no restart). A refusal is 422 for a value (`empty_value`,
    `bad_value`, with `key` naming the file's key: BUCKET_NAME,
    APPLICATION_KEY_ID, APPLICATION_KEY, TENANT, CATALOGUE_PUBLIC_KEY) and
    409 otherwise, with {code, message} (app.core.offsite_settings):
    `pairing_running`, `offsite_save_running`, `fisqua_linked`,
    `no_memory_directory`, `listing_failed`, `saved_credential_unusable`
    among them.
    `replace` is needed when the unit has a different storage key.
    """
    from app.core import offsite_settings

    fields = {"BUCKET_NAME": body.bucketName, "APPLICATION_KEY_ID": body.applicationKeyId.get_secret_value(),
              "APPLICATION_KEY": body.applicationKey.get_secret_value(), "TENANT": body.tenant,
              "CATALOGUE_PUBLIC_KEY": body.cataloguePublicKey}
    try:
        return offsite_settings.save_form(db, fields, replace=body.replace, actor=current_user.username)
    except offsite_settings.Refused as exc:
        raise _offsite_refused(exc) from None


def import_offsite_settings(
    body: OffsiteImport,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Import captua-offsite.txt from a drive Captua mounted. Admin only.

    `not_a_drive` (400) unless the path, taken as written and never
    resolved, names a mount point directly under the mounts base
    (offsite_settings.open_stick). Otherwise as POST /system/offsite, with
    the file's own refusals (422: `file_missing`, `file_not_regular`,
    `file_too_large`, `file_unreadable`, `file_not_deletable`,
    `file_not_text`, `bad_line` and `unknown_key` with `line`,
    `duplicate_key`, `missing_key`); every refusal past the path carries
    stickFile `kept`. After a verified save the stick's copy is deleted:
    stickFile `deleted`, or `not_deleted` when that failed or the file
    there is no longer the one read.
    """
    from app.core import offsite_settings

    try:
        return offsite_settings.import_stick(db, body.mountpoint, base=system_storage._MOUNT_BASE, replace=body.replace,
                                             actor=current_user.username)
    except offsite_settings.Refused as exc:
        raise _offsite_refused(exc) from None


# ==============================================================================
# The old objects an adoption left in the bucket (NEH-387, app.core.offsite_retired)
# ==============================================================================

RETIRED_KEYS_NOTE = ("This unit cannot delete anything in the bucket: its key can upload and list only. A key "
                     "marked deletable has its bytes verified at its new key, and can be deleted by someone "
                     "holding the bucket's own credentials.")


class RetiredKeyOut(BaseModel):
    key: str
    kind: str
    retired_at: Optional[datetime] = None
    volume_id: Optional[int] = None
    volume_stem: Optional[str] = None
    image_id: Optional[int] = None
    shot_id: Optional[int] = None
    current_key: Optional[str] = None
    deletable: bool


class RetiredKeysOut(BaseModel):
    note: str
    totals: dict
    keys: list[RetiredKeyOut]


def retired_offsite_keys(
    format: Literal["json", "text"] = Query("json", description="text: the deletable keys only, one per line"),
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Every retired offsite key, for the person who deletes the old objects; admin only. Deletes nothing.

    Each key with its kind, when it was retired, the volume and the image or
    colour card shot it now belongs to (a page's kinds are `capture` and
    `preview`, a shot's `colour_card_shot` and `colour_card_preview`), its
    new key and whether it is deletable
    (app.core.offsite_retired.retired_keys), and the totals. With
    `format=text`, the deletable keys alone as plain text, one per line,
    relative to the remote, to hand to a deletion run with the bucket's own
    credentials.
    """
    from fastapi.responses import PlainTextResponse

    from app.core.offsite_retired import retired_keys

    keys = retired_keys(db)
    db.rollback()  # no transaction stays open from the read
    if format == "text":
        return PlainTextResponse("".join(f"{k['key']}\n" for k in keys if k["deletable"]))
    deletable = sum(1 for k in keys if k["deletable"])
    return {"note": RETIRED_KEYS_NOTE,
            "totals": {"keys": len(keys), "deletable": deletable, "not_deletable": len(keys) - deletable},
            "keys": keys}
