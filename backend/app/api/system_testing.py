"""The /system routes for the testing space and its account (app.core.testing_space).

GET and PUT /testing, PATCH /testing/account, POST /testing/clear and
GET /testing/usb, with the refusal of a drive a USB copy is using.

The handlers are registered on the router in app.api.system, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_testing_space_admin.py tests/unit/test_testing_space_reserve.py
tests/unit/test_testing_space_usb.py

Version: 0.5.0
"""

from typing import Annotated, Optional

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy.orm import Session

from app.api.deps import get_db_dependency
from app.core.testing_space import (
    MAX_EXPIRY_DAYS, MAX_RESERVE_GB, MIN_EXPIRY_DAYS, MIN_RESERVE_GB, USERNAME_MAX_LENGTH,
)
from app.models.user import User
from app.api.system_access import allow_admin


# ---------------------------------------------------------------------------
# The testing space and its account (app.core.testing_space)
# ---------------------------------------------------------------------------

# The testing account's username is stripped of surrounding whitespace and is then 1 to
# USERNAME_MAX_LENGTH characters. Its password is kept as sent and carries no constraint
# here, so a 422 validation body never echoes it; app.core.testing_space refuses an
# empty one (password_empty).
_TestingUsername = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1,
                                                    max_length=USERNAME_MAX_LENGTH)]


class TestingUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: Annotated[bool, Field(strict=True)]
    username: Optional[_TestingUsername] = None
    password: Optional[str] = None
    # Absent leaves the stored value; null is refused, as is anything but an integer in range.
    expiry_days: Annotated[int, Field(strict=True, ge=MIN_EXPIRY_DAYS, le=MAX_EXPIRY_DAYS)] = None
    reserve_gb: Annotated[int, Field(strict=True, ge=MIN_RESERVE_GB, le=MAX_RESERVE_GB)] = None


class TestingAccountUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: Optional[_TestingUsername] = None
    password: Optional[str] = None

    @model_validator(mode="after")
    def _something_to_change(self):
        if self.username is None and self.password is None:
            raise ValueError("Give a username, a password, or both.")
        return self


def _space_refused(exc) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.detail())


def get_testing(
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """The testing space's settings and account. Admin only, in every mode.

    {enabled, username, account_active, expiry_days, reserve_gb, free_gb,
    projects, volumes}: `reserve_gb` is the free space, in GB of 10^9 bytes,
    kept for real work, below which the testing account's captures are
    refused; `free_gb` is the free space on the file system that holds the
    active projects root, rounded to one decimal, or null when it cannot be
    read. `username` is null while the unit has no testing account; `projects`
    and `volumes` count the testing projects and the testing volumes at
    every level. The password is never part of it.
    """
    from app.core import testing_space

    return testing_space.as_api(db)


def put_testing(
    payload: TestingUpdate,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Switch the testing space on or off, and set how long testing volumes are kept. Admin only.

    Returns the GET /system/testing body. Switching on with no testing
    account creates it from `username` and `password` (422
    `account_required` when either is missing); with one, it is made active
    again and the `username` and `password` sent are applied. Switching off
    makes the account inactive and ends its sessions: every token issued
    before is refused, also after the space is switched on again. A new
    password ends them too; a new username or `expiry_days` does not. The
    testing material is left as it is; it expires on its own dates. `username` or `password` sent with
    `enabled: false` is 422 `space_off`; an empty password, 422
    `password_empty`; one that cannot be encoded, 422 `password_invalid`. A username another user
    holds is 409 `username_taken`; a second testing account created
    meanwhile, 409 `account_exists`. A new `expiry_days` (1 to 365) shifts
    every testing volume's testing_expires_at by the difference, in the same
    transaction. `reserve_gb` (1 to 10000) is stored. Nothing is sent to Fisqua. Logged `testing_space_changed`,
    `testing_account_created`, `testing_account_changed`.
    """
    from app.core import testing_space

    try:
        testing_space.change(db, actor=current_user.username, enabled=payload.enabled,
                             username=payload.username, password=payload.password,
                             expiry_days=payload.expiry_days, reserve_gb=payload.reserve_gb)
    except testing_space.SpaceRefused as exc:
        raise _space_refused(exc)
    return testing_space.as_api(db)


def patch_testing_account(
    payload: TestingAccountUpdate,
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Give the testing account a new username, a new password, or both. Admin only.

    Returns the GET /system/testing body. 404 `no_testing_account` when the
    unit has none; 409 `username_taken` for a username another user holds;
    422 `password_empty` for an empty password, `password_invalid` for one
    that cannot be encoded; 422 when neither is given.
    A new password ends the account's sessions: every token issued before
    is refused. A new username leaves them. The account's active flag is
    left as it is. Nothing is sent to Fisqua. Logged
    `testing_account_changed`.
    """
    from app.core import testing_space

    try:
        testing_space.change_account(db, actor=current_user.username,
                                     username=payload.username, password=payload.password)
    except testing_space.SpaceRefused as exc:
        raise _space_refused(exc)
    return testing_space.as_api(db)


def clear_testing(
    current_user: User = Depends(allow_admin),
    db: Session = Depends(get_db_dependency),
):
    """Remove every testing volume and then every testing project, whatever their dates. Admin only.

    Answers {projects, volumes, skipped}: the projects and volumes removed,
    and the volumes left because a capture held them. A held sub-volume
    leaves its whole top-level volume, and `skipped` counts every volume in
    that tree. A project that still holds a volume is left. Each volume
    tree and project is removed in its own try; one that fails is logged and
    counted in `skipped`, and the answer is always 200 with the three counts.
    409 `testing_purge_running`, at once, while the scheduled run holds the
    purge. The testing account and the settings stay. No
    body. Logged `testing_space_cleared`.
    """
    from app.core import testing_space_purge

    try:
        return testing_space_purge.clear(db, actor=current_user.username)
    except testing_space_purge.PurgeRunning:
        raise HTTPException(status_code=409, detail={"code": testing_space_purge.TESTING_PURGE_RUNNING,
                                                     "message": testing_space_purge.TESTING_PURGE_RUNNING_MESSAGE})


def list_testing_usb_drives(
    current_user: User = Depends(allow_admin),
):
    """The USB drives a testing volume can be copied to, and the copy running now.

    Admin and the testing account. {drives: [{name, label, size, fstype,
    free_bytes}], active: {volume_id, job_id} | null}. `drives` is
    app.core.usb_drives.eligible_drives: unmounted vfat or exFAT partitions of
    USB disks that are not the unit's own; `size` is in bytes and
    `free_bytes` is always null, since an offered drive is not mounted.
    `active` is the copy that holds the unit's one slot (queued or running),
    whoever started it, and null otherwise; its `volume_id` is null for
    a quick scan's copy (app.api.quick_scan), which shares the slot. The testing account starts
    copies of testing volumes only, and the status route answers only for
    a volume the caller reaches.
    """
    from app.core import usb_copy_registry, usb_drives

    return {"drives": usb_drives.eligible_drives(), "active": usb_copy_registry.usb_copies.active()}


def _refuse_usb_copy_drive(*, device=None, path=None) -> None:
    """HTTPException 409 `usb_copy_running` when a USB copy holds this device or a path at or below its mountpoint."""
    from app.core import usb_copy, usb_copy_registry

    if usb_copy_registry.usb_copies.holds_drive(device=device, path=path):
        raise HTTPException(status_code=409, detail={
            "code": usb_copy.USB_COPY_RUNNING, "message": usb_copy.MESSAGES[usb_copy.USB_COPY_RUNNING]})
