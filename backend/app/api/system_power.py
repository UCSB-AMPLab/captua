"""The /system route that shuts the unit down or restarts it.

POST /power, run through the system helper after the response, and refused
while a quick scan's copy to a USB drive is running (with the camera kind
routes' refusal, app.api.system_camera_kind).

The handler is registered on the router in app.api.system, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_system_power.py tests/unit/test_quick_scan_usb.py

Version: 0.5.0
"""

import os
import shutil
import subprocess
from typing import Literal

from fastapi import BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.auth import get_current_user
from app.api.deps import get_db_dependency
from app.models.user import User
from app.core.system_helper import HELPER
from app.api.system_access import logger
from app.api.system_camera_kind import _camera_kind_refused


# ---------------------------------------------------------------------------
# Power management
# ---------------------------------------------------------------------------

class PowerRequest(BaseModel):
    action: Literal["poweroff", "reboot"]


def _run_power_action(action: str) -> None:
    """Invoke the privileged helper to power off or reboot the appliance.

    Runs in a background task after the HTTP response has been sent, so the
    reply isn't lost when the system goes down. Failures are logged (there is
    no client left to inform by the time this runs); stdin is closed so a
    misconfigured sudoers can never sit waiting for a password until the
    timeout.
    """
    try:
        result = subprocess.run(
            ["sudo", HELPER, action],
            capture_output=True, text=True, timeout=30,
            stdin=subprocess.DEVNULL,
        )
        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip() or "no output"
            logger.error("Power action %s failed (rc=%s): %s",
                         action, result.returncode, detail)
    except Exception:
        logger.exception("Power action %s failed", action)


def power_control(
    body: PowerRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db_dependency),
):
    """Power off or reboot the appliance. Any authenticated user may call this.

    Refused with 409 `usb_copy_running` while a quick scan's pictures are
    copied to a USB drive, as a change of the camera kind is.

    This is intentionally NOT admin-only: the operators who run the toolkit are
    often non-technical staff, and anyone with physical access can already pull
    the plug - a graceful shutdown from the UI is strictly safer than that.

    The action is audit-logged and committed *before* it is triggered (the DB is
    about to go down), then dispatched via a BackgroundTask so the HTTP response
    is sent before the machine powers off.
    """
    # Refuse honestly on machines without the helper (dev Docker, non-Pi hosts)
    # rather than pretending we scheduled a shutdown that will never happen.
    if shutil.which("sudo") is None or not os.path.exists(HELPER):
        raise HTTPException(
            status_code=501,
            detail="Power control is not available on this device.",
        )
    # A quick scan's copy to a USB drive (app.core.unit_activity.FILE_COPY):
    # cut, it leaves the drive mounted and the pictures with an unchecked copy.
    from app.core import unit_activity
    if unit_activity.in_progress(unit_activity.FILE_COPY):
        raise _camera_kind_refused("usb_copy_running")

    from app.core.audit import log_event
    log_event(db, level="INFO", category="system", action="power_" + body.action,
              actor=current_user.username)

    background_tasks.add_task(_run_power_action, body.action)

    if body.action == "poweroff":
        message = "The device will shut down in a few seconds."
    else:
        message = "The device will restart in a few seconds."
    return {"action": body.action, "message": message}
