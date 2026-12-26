"""Colour card shot names: the name Captua gives a shot, and the set number read back from a file name.

A shot of set <nn> by camera <n> is `<stem>-cal_<nn>_c<n>` followed by its
suffix (app.core.colour_card, module header). shot_set_number reads the set
number back from any file a shot leaves, temporary and backup names
included, and ignores every other name. Split from app.core.colour_card,
which imports these names, so its callers are unchanged.

Its tests are in backend/tests/unit/test_colour_card.py.

Version: 0.5.1
"""
import re
from typing import Optional

from app.core.paths import RAW_SIDECAR_SUFFIX, RAW_SUFFIXES

# A shot's name: `<stem>{SHOT_MARK}<nn>{CAMERA_MARK}<n>`, then its suffix (module header).
SHOT_MARK, CAMERA_MARK = "-cal_", "_c"


def shot_stem(stem: str, number: int, camera_index: int) -> str:
    return f"{stem}{SHOT_MARK}{number:02d}{CAMERA_MARK}{camera_index}"


# The highest set number counted from a name or a manifest line. A volume
# has a handful of sets; a higher number in a name is not a set Captua made.
# The bound is far below the INTEGER column of colour_card_sets.number, so a
# name cannot bring the numbers the rows then continue from near its end.
SET_NUMBER_MAX = 9999

# What follows a shot_stem in the names take_shot and _save_shot write: a
# master's or an extra file's suffix (the capture encodings of CameraConfig,
# a RAW suffix, a raw sidecar's `.raw`), `_preview.jpg`, a backup name's
# `.old-<hex>` before either, or a temporary name's `.part-<hex>` before
# either (the backend may change the temporary master's suffix).
_SHOT_SUFFIX = "|".join(sorted({"jpg", "jpeg", "png", "bmp", "rgb", "yuv420", RAW_SIDECAR_SUFFIX.lstrip(".")}
                               | {suffix.lstrip(".") for suffix in RAW_SUFFIXES}))
_HEX = "[0-9a-f]{8}"
_SHOT_TAIL = re.compile(
    rf"(?:\.part-{_HEX})?(?:_preview(?:\.old-{_HEX})?\.jpg|(?:\.old-{_HEX})?\.(?i:{_SHOT_SUFFIX}))")


def shot_set_number(stem: str, name: str) -> Optional[int]:
    """The set number in `name` when it is a name Captua writes for a shot of `stem`; else None.

    The name must be a shot_stem of `stem` exactly (the number and camera
    read from it, put back through shot_stem, give the same characters),
    followed by one of the tails Captua writes (_SHOT_TAIL): a suffix,
    `_preview.jpg`, or a temporary or backup name's `.part-<hex>` or
    `.old-<hex>`, so every file a shot leaves keeps its number. Any other
    file in the folder (a note, a copy under another name) is ignored, and
    so is a number above SET_NUMBER_MAX.
    """
    head = f"{stem}{SHOT_MARK}"
    if not name.startswith(head):
        return None
    digits, mark, rest = name[len(head):].partition(CAMERA_MARK)
    if not mark or not (digits.isascii() and digits.isdigit()):
        return None
    camera = rest[:len(rest) - len(rest.lstrip("0123456789"))]
    if not camera:
        return None
    number = int(digits)
    end = len(head) + len(digits) + len(mark) + len(camera)
    if name[:end] != shot_stem(stem, number, int(camera)):
        return None
    if number > SET_NUMBER_MAX or not _SHOT_TAIL.fullmatch(name[end:]):
        return None
    return number
