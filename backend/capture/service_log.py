"""
This module holds the capture service's log: the rotating file
capture_service.log under the log directory, the logger "capture_service"
that writes to it (subprocess_logger), and picamera2's own log routed into
the same file. Every service_* module logs through it.

Its tests are in backend/tests/unit (test_dual_capture_and_preview_frame_pins.py);
run them with pytest from backend/.

Version: 0.5.0
"""

from .utils import setup_rotating_logger

from app.core.config import settings

LOG_FILE = settings.log_dir / "capture_service.log"
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

subprocess_logger = setup_rotating_logger(
    log_file=str(LOG_FILE),
    logger_name="capture_service"
)

# Route picamera2's own log output into the same rotating log file.
# picamera2 uses Python's standard logging under the "picamera2" namespace,
# so we attach a single RotatingFileHandler from the existing logger.
import logging as _logging
from logging.handlers import RotatingFileHandler as _RFH
_picamera2_logger = _logging.getLogger("picamera2")
if not _picamera2_logger.handlers:
    _rfh = next((h for h in subprocess_logger.handlers if isinstance(h, _RFH)), None)
    if _rfh:
        _picamera2_logger.setLevel(_logging.DEBUG)
        _picamera2_logger.addHandler(_rfh)
