"""
This module deals with _ChdkBody, the state the CHDK backend holds for one
open body: its pychdk device, its lock, its identity and parity, and what has
been settled on it since it was opened.

Its tests are in backend/tests/unit (test_chdk_*.py); run them with pytest
from backend/.

Version: 0.5.0
"""

import threading



class _ChdkBody:
    """One open camera, and everything the backend has learned about it.

    Keyed by its USB bus and address, which is what identifies the thing on
    the wire; the hardware id is what identifies the body across replugs and
    is read from the card or the USB serial.

    The lock is the body's own, and serialises everything that talks to it -
    capture, preview, the card read - because pychdk assumes one thread per
    device.
    """

    def __init__(self, info, device, model):
        self.info = info
        self.device = device
        self.model = model
        self.lock = threading.RLock()
        # From A/OWN.TXT: the parity, lowercased, and the body's own id.
        self.side = None
        self.camera_id = None
        self.card_read = False
        # Set when another body claims the same parity, and when another
        # body answers to the same hardware id. Either refuses capture on
        # both bodies until the side route settles it; they are different
        # faults and say so.
        self.collision = None
        self.identity_clash = None
        # Record mode is switched once per body: a viewport and a remote
        # capture both need it, and the switch costs seconds.
        self.in_record_mode = False
        # When ALT mode was last asserted, by _monotonic; None on a body that
        # has not had it asserted since it was opened.
        self.alt_asserted_at = None
        # When the last remote capture returned its data, by _monotonic; None
        # on a body that has not shot since it was opened. The live view waits
        # until _SHOT_SETTLE_S has passed since then (chdk_live_view).
        self.shot_at = None
        # When the backend last talked to the body, by _monotonic; set by
        # _note_traffic. The keep-alive reads it to tell an idle body from a
        # busy one.
        self.last_traffic_at = None
        # Optical zoom. zoom_steps is get_zoom_steps(), read once after the
        # body first reaches record mode; None until then, or when the camera
        # does not answer a positive integer. zoom_step is the step the
        # backend last read back with get_zoom(); None until known.
        self.zoom_steps = None
        self.zoom_step = None
        # The camera's clock, minus the unit's, in seconds, as last measured;
        # None until measured. clock_checked is True once the clock has been
        # read on this open body, so it is read once per open.
        self.clock_offset_s = None
        self.clock_checked = False
        # The _OPEN_SETTINGS and the unit's exposure sent on this open body:
        # settings_checked is True once they have been, and
        # settings_unconfirmed names those the camera refused or read back
        # with another value. exposure_read holds, for each setting of the
        # unit's exposure that was sent, the administrator's name for the
        # value the camera read back, None when it answered nothing known.
        self.settings_checked = False
        self.settings_unconfirmed = []
        self.exposure_read = {}
        # The Canon image file number of the last picture saved from this
        # body, when its EXIF carried one; None otherwise.
        self.last_file_number = None
        # Focus lock. focus_locked is None until the body reaches record
        # mode, then True while the backend holds a lock the camera
        # confirmed and False otherwise. focus_distance is the distance in mm
        # get_focus() answered for that lock, or None. focus_stale is set
        # when the zoom moved after the last lock, or when a stored focus was
        # taken at a step other than the one the camera reports on opening.
        # focus_restore_failed is set when a stored focus was sent on
        # entering record mode and the camera did not report it back.
        #
        # The rule these fields keep: the camera holds no focus lock that
        # focus_locked does not report, and a stored focus is restored only
        # when the camera reports the zoom step stored with it. The stored
        # focus is one registry value, {"distance": mm, "zoom_step": step},
        # so the distance cannot be read with any step but its own. Every
        # write:
        #   zoom_step: _read_zoom only, from get_zoom(), called by
        #     _settle_zoom and _move_zoom.
        #   focus_locked / focus_distance / focus_restore_failed:
        #     _settle_opened_body (False, after set_aflock(0)),
        #     _settle_focus (restore), _drop_focus_after_zoom,
        #     _lock_focus_once (confirmed, or released after an
        #     unconfirmed readback), _unlock_focus_once.
        #   focus_stale: _settle_focus (stored step differs from the
        #     reported one), _drop_focus_after_zoom, _lock_focus_once and
        #     _unlock_focus_once (cleared).
        #   stored focus: _store_focus from _lock_focus_once (with the
        #     reported step; not stored when none was reported), and
        #     _clear_stored_focus from _set_zoom_step_once (the reported
        #     step changed) and _unlock_focus_once.
        # set_aflock(0) is sent when the body first reaches record mode,
        # before any other zoom or focus script, so the camera's lock is
        # known after opening. A body opened by a focus lock or unlock
        # request has no stored focus restored, since the request replaces
        # or removes it. Every set_aflock(1) - the lock and the
        # restore script - is followed in the same operation by a confirmed
        # get_focus(), by set_aflock(0), or by eviction; every step change
        # reported by get_zoom() in a zoom request is followed by
        # set_aflock(0) or eviction. Not covered: a zoom changed with the
        # camera's own buttons is not seen until the next get_zoom(), so a
        # lock can be held, and reported, at a step it was not taken at.
        self.focus_locked = None
        self.focus_distance = None
        self.focus_stale = False
        self.focus_restore_failed = False
        # Live view instrumentation. The geometry is logged on the first frame
        # only; the rate every _FRAME_LOG_INTERVAL frames.
        self.geometry_logged = False
        self.frames = 0
        self.frames_at_last_report = 0
        self.last_frame_at = None
        self.interval_total = 0.0
        self.interval_count = 0
        self.interval_worst = 0.0

    @property
    def key(self):
        return (self.info.bus_num, self.info.device_num)

    @property
    def serial(self):
        """The USB serial with NUL characters and surrounding whitespace removed.

        pychdk 0.1.3 returns the A2500's serial with a trailing NUL byte. The
        raw value cannot be stored in a PostgreSQL text column, so every
        reader of the serial uses this property and none reads
        info.serial_num. None means the body reports no serial.
        """
        cleaned = (self.info.serial_num or "").replace("\x00", "").strip()
        return cleaned or None

    @property
    def port(self):
        return f"usb:{self.info.bus_num:03d},{self.info.device_num:03d}"

    @property
    def slug(self):
        """The prefix of the hardware id: the camera's USB product.

        Deliberately not the model name. The model is a string descriptor
        read over the wire, and a read that fails for its own reasons would
        otherwise give this body a second hardware id and lose the
        orientation and calibration saved under the first. The product id is
        in the enumeration record itself, is the same for every body of a
        model, and costs no conversation to obtain.
        """
        return f"canon{self.info.product_id:04x}"

    @property
    def hardware_id(self):
        """The body's stable identity, or None when it has none to give.

        The USB serial first, because it needs no card; the id line on the
        card when pyusb reads no serial. A body with neither is provisional
        and must not reach the registry under a made-up name.
        """
        identity = self.serial or self.camera_id
        return f"{self.slug}_{identity}" if identity else None
