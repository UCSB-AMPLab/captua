"""
This module deals with the capture format chosen for each CHDK body
(ChdkImageFormatMixin): the choice stored in the camera registry, its cache,
and the settings routes that read and change it.

Its tests are in backend/tests/unit (test_chdk_raw_capture.py); run them
with pytest from backend/.

Version: 0.5.0
"""

from .base import normalise_image_format
from .chdk_capture import _IMAGE_FORMATS


class ChdkImageFormatMixin:
    """ChdkBackend's capture format per body."""

    # ------------------------------------------------------------------
    # Capture format
    # ------------------------------------------------------------------

    def capture_image_format(self, camera_index):
        """The capture format stored for the body at this index, or None.

        None when nothing is stored, when no body holds the index, and for a
        body with no identity or an ambiguous one. The record capture routes
        put the answer in the capture's CameraConfig.
        """
        body = self._body_at(camera_index)
        if body is None or body.hardware_id is None or body.identity_clash:
            return None
        with self._map_lock:
            return self._image_formats.get(body.hardware_id)

    def _load_image_formats(self):
        """Read the stored capture format of every open body not yet cached.

        Called at the end of each enumeration. A body is read once per
        backend; after that the cache answers, and apply_dslr_settings keeps
        it equal to the registry.
        """
        with self._map_lock:
            bodies = list(self._bodies.values())
        for body in bodies:
            hardware_id = body.hardware_id
            if hardware_id is None or body.identity_clash:
                continue
            with self._image_format_lock:
                with self._map_lock:
                    if hardware_id in self._image_formats:
                        continue
                stored = self._stored_image_format(body)
                with self._map_lock:
                    self._image_formats[hardware_id] = stored

    def _stored_image_format(self, body):
        """The capture format stored in the registry for this body, or None.

        A registry that cannot be opened or read is logged and treated as
        holding nothing, as is a stored value normalise_image_format does not
        recognise: the body captures JPEG. A stored RAW, the old name, is read
        as RAW+JPEG.
        """
        try:
            registry = self._registry_factory()
            entry = registry.get_camera_by_id(body.hardware_id) if registry else None
        except Exception as exc:
            self.logger.warning(
                f"[chdk] {body.port}: could not read the stored capture format "
                f"({exc!r}); the camera captures JPEG"
            )
            return None
        stored = entry.get("image_format") if entry else None
        if stored is None:
            return None
        image_format = normalise_image_format(stored)
        if image_format is None:
            self.logger.warning(
                f"[chdk] {body.port}: the stored capture format {stored!r} is "
                f"not one of {', '.join(_IMAGE_FORMATS)}; it is ignored and "
                "the camera captures JPEG"
            )
            return None
        return image_format

    def get_dslr_settings(self, camera_index):
        """The settings route's view of a CHDK body: its capture format alone.

        The other fields are None: a CHDK body's shutter speed and ISO are not
        read back from the camera. image_format is "JPEG" when nothing is
        stored, which is what a capture then takes.

        Raises:
            RuntimeError: No body holds the index.
        """
        if self._body_at(camera_index) is None:
            raise RuntimeError(f"No CHDK camera is open at index {camera_index}")
        return self._format_settings(camera_index)

    def apply_dslr_settings(self, camera_index, settings):
        """Store the capture format for the body at this index.

        Only image_format is taken, and only a value normalise_image_format
        recognises; the old name RAW is stored as RAW+JPEG.
        Nothing is sent to the camera. The value is written to the camera
        registry under the body's hardware id, registering the body first
        when the registry does not know it, and then to the cache. With no
        registry available it is kept in memory only, with a warning, and a
        backend restart loses it. A body with no identity, or one another
        body answers to, cannot hold one: such a body is refused for capture
        in any case, and a value kept for it could not follow it once it has
        an identity.

        Returns:
            The settings as get_dslr_settings reports them.

        Raises:
            RuntimeError: Another setting was given, the format is not one
                this backend captures, no body holds the index, or the body
                has no identity of its own.
        """
        others = sorted(
            name for name, value in settings.items()
            if value is not None and name != "image_format"
        )
        if others:
            raise RuntimeError(
                f"A CHDK camera takes only image_format here, not "
                f"{', '.join(others)}"
            )
        asked = settings.get("image_format")
        image_format = normalise_image_format(asked)
        if asked is not None and image_format is None:
            raise RuntimeError(
                f"A CHDK camera captures {' or '.join(_IMAGE_FORMATS)}, not "
                f"{asked}"
            )
        body = self._body_at(camera_index)
        if body is None:
            raise RuntimeError(f"No CHDK camera is open at index {camera_index}")
        if body.hardware_id is None or body.identity_clash:
            raise RuntimeError(
                f"The camera on {body.port} has no identity of its own yet, so "
                "a capture format cannot be kept for it"
            )
        if image_format is not None:
            with self._image_format_lock:
                self._store_image_format(body, camera_index, image_format)
                with self._map_lock:
                    self._image_formats[body.hardware_id] = image_format
            self.logger.info(
                f"[chdk] {body.port}: capture format set to {image_format}"
            )
        return self._format_settings(camera_index)

    def _store_image_format(self, body, camera_index, image_format):
        """Write the capture format to the registry, as _store_zoom_step writes a step.

        A registry write that fails propagates, and the cache is then left
        as it was.
        """
        hardware_id = body.hardware_id
        registry = self._registry_factory()
        if registry is None:
            self.logger.warning(
                f"[chdk] {body.port}: capture format {image_format} kept in "
                "memory only; the camera registry is not available"
            )
            return
        if registry.get_camera_by_id(hardware_id) is None:
            registry.register_resolved(
                hardware_id,
                {
                    "model": body.model,
                    "serial": body.serial,
                    "location": f"USB {body.port}",
                    "id": body.port,
                    "index": camera_index,
                },
                camera_index,
            )
        registry.update_image_format(hardware_id, image_format)

    def _format_settings(self, camera_index):
        return {
            "iso": None,
            "shutter_speed": None,
            "aperture": None,
            "image_format": self.capture_image_format(camera_index) or "JPEG",
            "focus_mode": None,
            "flash_mode": None,
            # The format stored for the body, None when none is: what
            # image_format reports when one is stored.
            "stored_image_format": self.capture_image_format(camera_index),
        }
