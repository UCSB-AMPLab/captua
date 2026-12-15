"""
This module deals with the live controls of a running Pi camera
(Picamera2ControlsMixin): the digital zoom set as a ScalerCrop inside the
configuration's unzoomed rectangle, and picamera2 controls applied without a
capture.

Its tests are in backend/tests/unit (test_preview_stream_config.py); run them
with pytest from backend/.

Version: 0.5.0
"""


class Picamera2ControlsMixin:
    """The digital zoom and live controls of Picamera2Backend."""

    def apply_zoom(self, camera_index: int, zoom_factor: float) -> None:
        """
        Apply digital zoom via ScalerCrop on the running preview stream.

        Sets the sensor Region of Interest to a crop of 1/zoom_factor of the
        configuration's own unzoomed rectangle, centred inside it (see the
        module docstring - on a 16:9 configuration off a 4:3 readout that
        rectangle is a band, not the pixel array). zoom_factor=1.0 restores
        that rectangle exactly. Zoom is preview-only: capture_image() resets
        ScalerCrop to it and then waits for a frame actually exposed at it.

        Takes the per-camera lock for the whole body, so a zoom change cannot
        interleave with that frame selection and re-crop the sensor between
        the reset and the request the still keeps.

        Args:
            camera_index: The camera index.
            zoom_factor:  Zoom multiplier in the range [1.0, 8.0].
        """
        lock = self._get_camera_lock(camera_index)
        with lock:
            picam2 = self._cameras.get(camera_index)
            if picam2 is None:
                self.logger.debug(
                    f"apply_zoom: camera {camera_index} not yet open, skipping"
                )
                return
            if not picam2.started:
                self.logger.debug(
                    f"apply_zoom: camera {camera_index} not started, skipping"
                )
                return

            zoom = max(1.0, min(float(zoom_factor), 8.0))
            unzoomed = self._unzoomed_rect(picam2, camera_index)
            if unzoomed is None:
                self.logger.warning(
                    f"apply_zoom: no unzoomed ScalerCrop known for camera {camera_index}"
                )
                return

            base_x, base_y, base_w, base_h = unzoomed
            crop_w = int(base_w / zoom)
            crop_h = int(base_h / zoom)
            crop_x = base_x + (base_w - crop_w) // 2
            crop_y = base_y + (base_h - crop_h) // 2
            try:
                picam2.set_controls({"ScalerCrop": (crop_x, crop_y, crop_w, crop_h)})
                self.logger.debug(
                    f"Camera {camera_index} zoom {zoom:.1f}x: "
                    f"ScalerCrop=({crop_x},{crop_y},{crop_w},{crop_h})"
                )
            except Exception as e:
                self.logger.warning(
                    f"Failed to apply zoom to camera {camera_index}: {e}"
                )

    def apply_controls(self, camera_index: int, controls: dict) -> None:
        """
        Apply picamera2 controls to a running camera without a full capture.

        Used by the settings and focus endpoints to update live camera
        parameters (exposure, colour gains, lens position, etc.) so that
        the next preview frame reflects the new values.

        Does nothing if the camera has not been initialised yet.

        Args:
            camera_index: The camera index.
            controls: Dict of picamera2 control names -> values.
        """
        picam2 = self._cameras.get(camera_index)
        if picam2 is None:
            self.logger.debug(
                f"apply_controls: camera {camera_index} not yet open, skipping"
            )
            return
        if not picam2.started:
            self.logger.debug(
                f"apply_controls: camera {camera_index} not started, skipping"
            )
            return
        try:
            picam2.set_controls(controls)
            self.logger.debug(f"Applied controls to camera {camera_index}: {controls}")
        except Exception as e:
            self.logger.warning(f"Failed to apply controls to camera {camera_index}: {e}")
