"""
This module deals with the calibrations a Pi camera runs on its cached
Picamera2 instance (Picamera2CalibrationMixin): the autofocus cycle that
reads the lens position, and the white balance cycle that reads the converged
colour gains. Both hold the camera's lock and leave the camera stopped, with
its configuration caches dropped.

Its tests are in backend/tests/unit (test_preview_stream_config.py); run them
with pytest from backend/.

Version: 0.5.0
"""

import time


class Picamera2CalibrationMixin:
    """The autofocus and white balance calibrations of Picamera2Backend."""

    def run_autofocus_calibration(self, camera_index: int, img_size: tuple) -> dict:
        """
        Run an autofocus calibration cycle using the cached Picamera2 instance.

        Acquires the per-camera lock so this is safe to call while preview
        polling is active - it blocks until any in-flight preview completes,
        then holds the lock for the duration of the AF cycle.

        Unlike the legacy ``CameraCalibration`` class, this method does NOT
        open a second ``Picamera2`` instance.  Creating two libcamera
        connections to the same hardware corrupts both handles and leaves the
        service's cached instance in a broken state.

        After the AF cycle the camera is left *stopped* but not closed.
        ``_last_configs`` and ``_format_mode`` are cleared so the next
        preview/capture call knows to reconfigure from scratch.

        Args:
            camera_index: Camera index (0 or 1).
            img_size: Resolution tuple for the still capture configuration.

        Returns:
            Dict with keys: success, lens_position, distance_meters, af_time
        """
        lock = self._get_camera_lock(camera_index)
        with lock:
            picam2 = self._get_camera(camera_index)

            # Drop the caches before the body's configuration changes: the AF
            # cycle can raise, and a target left over from the previous mode
            # would be applied to this one.
            self._invalidate_camera_caches(camera_index)

            # Reconfigure to high-res still mode for the AF cycle
            if picam2.started:
                picam2.stop()

            still_config = picam2.create_still_configuration(
                main={"size": img_size}
            )
            picam2.configure(still_config)
            picam2.start()
            picam2.set_controls({"AfMode": 1})

            af_start = time.time()
            success = picam2.autofocus_cycle()
            af_time = time.time() - af_start

            result: dict = {
                "success": success,
                "af_time": af_time,
                "lens_position": None,
                "distance_meters": None,
            }

            if success:
                metadata = picam2.capture_metadata()
                lens_position = metadata.get("LensPosition")
                if lens_position is not None:
                    result["lens_position"] = lens_position
                    result["distance_meters"] = (
                        1.0 / lens_position if lens_position > 0 else float("inf")
                    )
                    self.logger.info(
                        f"Autofocus calibration camera {camera_index}: "
                        f"LensPosition={lens_position:.3f} dpt "
                        f"({af_time:.2f}s)"
                    )
            else:
                self.logger.warning(
                    f"Autofocus calibration failed for camera {camera_index} "
                    f"after {af_time:.2f}s"
                )

            # Leave the camera stopped. The caches were cleared on the way
            # in, so the next capture_image() / preview call reconfigures
            # cleanly whether or not this routine got here.
            picam2.stop()

            return result

    def run_white_balance_calibration(
        self, camera_index: int, stabilization_frames: int = 30
    ) -> dict:
        """
        Run a white balance calibration cycle using the cached Picamera2 instance.

        Acquires the per-camera lock, uses a preview configuration to collect
        ``stabilization_frames`` frames of AWB metadata, then reads the
        converged ColourGains.

        Like ``run_autofocus_calibration``, this method does NOT open a second
        Picamera2 instance - doing so would corrupt the service's cached handle.

        After the cycle the camera is left stopped; ``_last_configs`` and
        ``_format_mode`` are cleared so the next request reconfigures cleanly.

        Args:
            camera_index: Camera index (0 or 1).
            stabilization_frames: Frames to wait for AWB to converge (default 30).

        Returns:
            Dict with keys: success, awb_gains, colour_temperature, converged
        """
        lock = self._get_camera_lock(camera_index)
        with lock:
            picam2 = self._get_camera(camera_index)

            # Drop the caches before the body's configuration changes: the
            # metadata reads below can raise, and this preview configuration
            # has its own unzoomed rectangle.
            self._invalidate_camera_caches(camera_index)

            if picam2.started:
                picam2.stop()

            # Preview config is sufficient for metadata reads - much faster than still
            preview_config = picam2.create_preview_configuration(
                main={"size": (1920, 1080)}
            )
            picam2.configure(preview_config)
            picam2.start()

            # Enable AWB and let the algorithm converge over several frames
            picam2.set_controls({"AwbEnable": True, "AwbMode": 0})  # 0 = Auto

            awb_gains_history: list = []
            for _ in range(stabilization_frames):
                metadata = picam2.capture_metadata()
                gains = metadata.get("ColourGains")
                if gains:
                    awb_gains_history.append(gains)

            # Read final settled values
            final_metadata = picam2.capture_metadata()
            final_gains = final_metadata.get("ColourGains")
            colour_temp = final_metadata.get("ColourTemperature")

            result: dict = {
                "success": False,
                "awb_gains": None,
                "colour_temperature": None,
                "converged": None,
            }

            if final_gains:
                result["success"] = True
                result["awb_gains"] = list(final_gains)
                result["colour_temperature"] = colour_temp

                # Convergence: variance of last 10 samples < 0.05
                if len(awb_gains_history) >= 10:
                    recent = awb_gains_history[-10:]
                    r_vals = [g[0] for g in recent]
                    b_vals = [g[1] for g in recent]
                    result["converged"] = (
                        max(r_vals) - min(r_vals) < 0.05
                        and max(b_vals) - min(b_vals) < 0.05
                    )

                self.logger.info(
                    f"WB calibration camera {camera_index}: "
                    f"R={final_gains[0]:.3f}, B={final_gains[1]:.3f}"
                    + (f", ~{colour_temp}K" if colour_temp else "")
                )
            else:
                self.logger.warning(
                    f"WB calibration camera {camera_index}: "
                    "no ColourGains in metadata"
                )

            picam2.stop()

            return result
