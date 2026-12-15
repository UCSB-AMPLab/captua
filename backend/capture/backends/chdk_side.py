"""
This module deals with a body's page parity as the CHDK backend reads and
writes it on the card, in A/OWN.TXT (ChdkSideMixin: _is_absent,
_read_side_file, assign_side). How a parity maps to a camera index is in
chdk_backend's header.

Its tests are in backend/tests/unit (test_chdk_side.py,
test_chdk_enumeration.py); run them with pytest from backend/.

Version: 0.5.0
"""

import os
import secrets
import tempfile

from . import chdk_wire
from .chdk_errors import _name_failure, SideConflictError


# --- the side file ---------------------------------------------------------

# Where the parity lives. CHDK addresses the card root as A/, and pychdk's
# download_file/upload_file both take a card path.
SIDE_FILE = "A/OWN.TXT"

# Page parity to camera index. Fixed, and not a statement about the table:
# which parity the operator sees on the left is the kiosk's swap toggle.
_SIDE_INDEX = {"even": 0, "odd": 1}

# The role each parity suggests to the operator in the device list. Nothing
# places, gates or files a capture by it.
_ROLE_GUESS_BY_SIDE = {"even": "left", "odd": "right"}

# PTP_RC_GeneralError. A download of a file the card does not have comes back
# with this, and only this means "no such file"; any other response code is a
# body that has gone wrong and is evicted rather than read as unassigned.
_PTP_GENERAL_ERROR = 0x2002


# The route that writes a parity, named in every message that asks the
# operator to fix one.
_SIDE_ROUTE = "POST /cameras/side/{camera_index}"

# Hex characters in a minted body id. The library's parser accepts twelve to
# thirty-two, and the flasher mints twelve, so a body keeps the same shape of
# id whether the card was prepared at a workbench or assigned here.
_CAMERA_ID_BYTES = 6


class ChdkSideMixin:
    """ChdkBackend's methods that read and write a body's parity on its card."""

    def _is_absent(self, exc):
        """True when a download failed because the card has no such file."""
        return (
            isinstance(exc, chdk_wire.pychdk.PTPError)
            and getattr(exc, "code", None) == _PTP_GENERAL_ERROR
        )

    def _read_side_file(self, body):
        """Read A/OWN.TXT into the body. False means the body has to go.

        A general error from the download is the card saying it has no such
        file, which is an unassigned body and perfectly normal. Anything else
        is a body that has stopped answering properly, and reading that as
        "unassigned" would quietly put it on whichever index was free.

        The download and the three fields it publishes - the parity, the id
        and the flag that says the card has been read - are one operation
        under the body's own lock. What that buys is bounded and worth
        stating exactly. A capture is admitted by _row_error, which reads the
        body's hardware id, and that id is the card's when pyusb reads no USB
        serial; publishing outside the lock would let a rescan clear it between
        the check and the shutter, and a page would be written for a body that
        by then had no identity to record it under. Under the lock a capture sees the
        card state whole: all three fields as they were before the read, or
        all three as they are after it.

        It does not make a capture safe against the rest of _row_error. A
        body's collision and identity_clash are derived from the whole layout
        and are recomputed only where the layout is - in _assign_indices,
        when a scan republishes. So between a read that gives one body an id
        another body already answers to and the publish that re-derives the
        clashes, a capture can still be admitted against a clash nothing has
        computed yet. Closing that needs the derivation under this lock too,
        or the read folded into the publish; neither is done here.

        The parity is not part of this. Nothing on the capture path reads
        body.side - it is read by _assign_indices, _row and assign_side - so
        a parity reaches a filed page only through the index the layout gives
        the body, and the layout is what the publish barrier in _enumerate
        holds back while a capture is running.
        """
        with body.lock:
            try:
                raw = body.device.download_file(SIDE_FILE)
            except Exception as exc:
                self._note_traffic(body)
                if self._is_absent(exc):
                    body.side = None
                    body.camera_id = None
                    body.card_read = True
                    self.logger.warning(
                        f"[chdk] {body.port}: no {SIDE_FILE} on the card, so "
                        "this body has no page parity; it takes a free index "
                        f"in USB order until {_SIDE_ROUTE} gives it one"
                    )
                    return True
                self.logger.error(
                    f"[chdk] {body.port}: reading {SIDE_FILE} failed "
                    f"({exc!r}); dropping the body"
                )
                return False
            self._note_traffic(body)
            side, camera_id = chdk_wire.pychdk.parse_own_txt(raw)
            body.side = side.lower() if side else None
            body.camera_id = camera_id
            body.card_read = True
            return True

    def assign_side(self, camera_index: int, side: str) -> list:
        """Write a page parity onto the card of the body at this index.

        The parity lives on the camera's own card, so this is the only way to
        change it without a card reader: A/OWN.TXT is rewritten with the
        parity and the body's id, and every body is re-enumerated afterwards
        so the caller sees the layout the write produced rather than the one
        that went into it.

        The body's existing id is kept. A body that has none is given one,
        which is the point of assigning a parity to a compact whose USB serial
        pyusb cannot read: it is what lifts it out of provisional and lets it
        capture.

        The body is held from before the write until the new layout has been
        published, so nothing can use it while its card and its index
        disagree.

        Args:
            camera_index: Which body, as the device list numbers them.
            side: "odd" or "even", in any case.

        Returns:
            The device rows a rescan produced, the same shape list_devices
            returns. The body will usually have moved index.

        Raises:
            ValueError: side is not a page parity.
            SideConflictError: another connected body already shoots it.
                Two connected bodies cannot exchange parities directly; the
                error says how to do it in two steps.
            RuntimeError: no body at that index - including one dropped by a
                failing capture while this was waiting for it - the write
                failed, or the write landed but the rig could not be
                re-enumerated afterwards, in which case the body is dropped
                rather than left on a layout its card has left.
        """
        parity = str(side).strip().lower()
        if parity not in _SIDE_INDEX:
            raise ValueError(
                f"page parity must be one of {sorted(_SIDE_INDEX)}; got {side!r}"
            )

        # The check, the write and the republished layout are one operation.
        # Two requests for two unassigned bodies would otherwise both find the
        # parity free and both write it, and an enumeration landing in between
        # would publish a layout the write had already made wrong.
        with self._layout_lock:
            with self._map_lock:
                key = self._indices.get(camera_index)
                body = self._bodies.get(key) if key is not None else None
                if body is None:
                    raise RuntimeError(
                        f"Camera {camera_index} is not connected. Detected "
                        f"indices: {sorted(self._indices)}."
                    )
                holder = next(
                    (
                        other for other in self._bodies.values()
                        if other.side == parity and other.key != body.key
                    ),
                    None,
                )
                if holder is not None:
                    who = holder.serial or holder.camera_id or "no identity"
                    raise SideConflictError(
                        f"{holder.port} ({who}) already shoots {parity} pages. "
                        "Two connected bodies cannot exchange parities "
                        "directly: disconnect one, rescan, give the parity to "
                        "the body that is still connected, then reconnect the "
                        "other and give it the parity it should have."
                    )
                camera_id = body.camera_id
                if camera_id is None:
                    camera_id = secrets.token_hex(_CAMERA_ID_BYTES)
                elif body.serial is None and any(
                    other.key != body.key
                    and other.hardware_id is not None
                    and other.hardware_id == body.hardware_id
                    for other in self._bodies.values()
                ):
                    # This body answers to its card id, and another body
                    # answers to the same thing - two cards cut from one
                    # image. Writing it back would leave the pair as
                    # indistinguishable as it found them, and this route is
                    # the only repair tool the operator has, so the body is
                    # given an identity of its own.
                    #
                    # A body with a USB serial is deliberately not covered:
                    # it answers to that serial whatever its card says, so
                    # minting would destroy a good card id and repair
                    # nothing. The clash it is in belongs to the other body.
                    camera_id = secrets.token_hex(_CAMERA_ID_BYTES)
                    self.logger.info(
                        f"[chdk] body {camera_index} ({body.port}): its card "
                        f"id {body.camera_id} is another connected body's "
                        "identity as well; writing it a fresh one"
                    )

            payload = chdk_wire.pychdk.format_own_txt(
                parity.upper(), camera_id
            ).encode("utf-8")
            # Waiting for the body is waiting, and a capture that fails in
            # that window evicts and closes it. So the same revalidation a
            # capture does: the index still has to mean this body, and its
            # device still has to be open, or the upload would go through a
            # session that is already closed.
            with self._in_use(
                camera_index, "side assignment", refuse_unusable=False
            ) as body:
                handle, temp_path = tempfile.mkstemp(
                    prefix="captua_own_", suffix=".txt"
                )
                try:
                    with os.fdopen(handle, "wb") as scratch:
                        scratch.write(payload)
                    body.device.upload_file(temp_path, SIDE_FILE)
                except Exception as exc:
                    named = _name_failure(exc)
                    self.logger.error(
                        f"[chdk] body {camera_index} ({body.port}): writing "
                        f"{SIDE_FILE} failed with {named}: {exc}"
                    )
                    self._evict(body, f"writing {SIDE_FILE} failed with {named}")
                    raise RuntimeError(
                        f"Could not write {SIDE_FILE} on {body.port} "
                        f"({named}): {exc}"
                    ) from exc
                finally:
                    try:
                        os.unlink(temp_path)
                    except OSError:
                        pass

                self.logger.info(
                    f"[chdk] body {camera_index} ({body.port}): now shoots "
                    f"{parity} pages, id {camera_id}"
                )
                # The body stays reserved across the rescan, and that is the
                # point of doing it here rather than after. Between the write
                # and the new layout the card says one parity while the
                # published indices still say the other, and a capture that
                # got the body in that gap would pass its revalidation
                # against the layout being replaced and file its page under
                # an index the body no longer has. It would not fail; it
                # would quietly be wrong. The rescan re-enters this lock on
                # this thread, so holding it costs nothing but the wait it is
                # there to impose.
                try:
                    return self.rescan()
                except Exception as exc:
                    # The card has already changed, so the published layout
                    # is now a statement about a body that has left it. A
                    # rescan that fails leaves no way to correct that here,
                    # and leaving the body usable would accept a capture
                    # against an index it no longer has - the same wrong
                    # camera, reached through an error path. So it is
                    # dropped, which unmaps it and marks it for the retry
                    # every other failure gets, and the operator is told
                    # plainly that the write landed and the rig has not been
                    # re-read.
                    self.logger.error(
                        f"[chdk] body {camera_index} ({body.port}): "
                        f"{SIDE_FILE} was written but the rig could not be "
                        f"re-enumerated ({_name_failure(exc)}: {exc}); "
                        "dropping the body rather than leaving it on a layout "
                        "it has left"
                    )
                    self._evict(
                        body, f"{SIDE_FILE} was written but the rescan failed"
                    )
                    raise RuntimeError(
                        f"{SIDE_FILE} on {body.port} now says {parity}, but "
                        f"the cameras could not be re-enumerated afterwards "
                        f"({_name_failure(exc)}: {exc}), so the body was "
                        "dropped rather than left on the layout it has left. "
                        "Rescan once the bus is answering again."
                    ) from exc
