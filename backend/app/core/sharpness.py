"""The sharpness of each capture, and the warning drawn from it when a camera's focus moves.

A lens reports no focus position, so a focus ring turned during a session,
or a camera knocked out of its place, shows only in the pictures. Each page
capture's sharpness is measured when it is stored (score_image) and kept
with its image, in record_images.sharpness. After the capture, a picture
whose score falls below LESS_SHARP_FRACTION of the median of the earlier
scores of the same camera in the volume is flagged (warnings_of).

The score. The picture is read from the master, or from a RAW master's
`_preview.jpg` as the focal length is, decoded by Pillow at a reduced scale
(a JPEG's draft mode) and reduced to SCORE_PX on its long side, in grey,
so every camera's pictures are measured at the same scale whatever their
resolution. The grey copy is cut into tiles of TILE_PX. A tile holds
detail when its grey levels, divided by their mean, vary by
DETAIL_CONTRAST or more: writing, a drawing, a page edge, but not blank
paper and not the sensor's noise on it. Each tile with detail is scored by
the variance of the Laplacian of its grey levels divided by their mean,
the measure the Pi camera's focus sweep uses (capture.rpicam_lens.
sharpness), so a change in exposure does not read as a change in focus.
The picture's score is the SHARPEST_PERCENTILE percentile of those tile
scores: the sharpest parts of the page, so a page with one line of writing
scores as its writing does, and its blank paper does not lower it. A
picture with fewer than MIN_DETAIL_TILES tiles with detail (a blank page,
an empty glass) has no score, and nothing is judged from it; nor from a
picture that cannot be read. Defocus lowers the contrast of a tile far
less than it lowers its Laplacian, so a defocused page keeps its tiles
with detail and is judged.

The warning, by the camera's role (record_images.role, the page each
camera takes: "left", "right", or "single" in single-camera mode), against
the camera's earlier pictures: the current images of the volume (a picture
replaced by a retake is not one), with a score, taken since the operator
last confirmed which page each camera photographs, the same window as the
focal length warnings (app.core.focal_length). Their median is the
baseline. Before MIN_EARLIER of them are scored nothing is judged: the
first pictures of a volume include covers, blank leaves and the colour
card's neighbours, and a median of fewer than five scores rests on one or
two of them.

The warning, {"kind": "sharpness", "role": ..., "score": ..., "baseline":
...}, is stored with the focal length warnings, on the record
(records.focal_length_warnings), and shares their notice, their dismissal
and the 409 focal_length_notice_open. A notice is raised when the warning
is new: when the camera's previous picture in the window was not itself
less sharp than the pictures before it. So a run of less sharp pictures
raises one notice, and a retake that is still less sharp raises another,
since the picture it replaces is not counted.

Version: 0.5.0
"""

from __future__ import annotations

import logging
from datetime import timezone
from pathlib import Path
from statistics import median
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

SHARPNESS = "sharpness"

# The long side, in pixels, of the grey copy a picture is scored on: the
# size of the reduced preview (app.core.paths.REDUCED_PREVIEW_PX).
SCORE_PX = 1600
# The side of a tile, in pixels of the grey copy: about 25 by 16 tiles.
TILE_PX = 64
# A tile holds detail when the standard deviation of its grey levels is
# this fraction of their mean or more.
DETAIL_CONTRAST = 0.06
# The picture's score: this percentile of the scores of its tiles with detail.
SHARPEST_PERCENTILE = 98
# Fewer tiles with detail than this: no score.
MIN_DETAIL_TILES = 4
# No judgement before this many earlier scored pictures of the camera.
MIN_EARLIER = 5
# A picture below this fraction of its camera's baseline is flagged. Set
# from the pictures available in December 2026: 108 real page pictures,
# compared with the median of the others of the same volume and page,
# scored at least 0.66 of it, and the same pages with one line of writing
# left at least 0.64; copies defocused by a Gaussian blur of 0.1% of the
# long side, with the sensor's noise put back, scored at most 0.49, and
# most below 0.05. Pictures from more units and lenses may call for
# another value.
LESS_SHARP_FRACTION = 0.5


def _naive_utc(value):
	if value is None or value.tzinfo is None:
		return value
	return value.astimezone(timezone.utc).replace(tzinfo=None)


def _source(master: Path) -> Optional[Path]:
	"""The file a picture is scored from: a RAW master's `_preview.jpg`, else the master; None when it is not there."""
	from app.core.paths import is_raw_suffix, preview_sidecar_of

	source = preview_sidecar_of(master) if is_raw_suffix(master) else master
	return source if source.is_file() else None


def _reduced_grey(source: Path):
	"""The picture in grey, SCORE_PX on its long side (or smaller when it is), as floats."""
	import numpy as np
	from PIL import Image

	with Image.open(source) as img:
		img.draft("L", (SCORE_PX, SCORE_PX))
		grey = img.convert("L")
	width, height = grey.size
	scale = SCORE_PX / max(width, height)
	if scale < 1:
		size = (max(1, round(width * scale)), max(1, round(height * scale)))
		grey = grey.resize(size, Image.Resampling.BOX)
	return np.asarray(grey, dtype=np.float64)


def score_grey(grey) -> Optional[float]:
	"""The sharpness score of a grey picture (a 2-D array); None when fewer than MIN_DETAIL_TILES tiles hold detail."""
	import numpy as np

	rows, cols = grey.shape[0] // TILE_PX, grey.shape[1] // TILE_PX
	if rows * cols == 0:
		return None
	tiles = (grey[: rows * TILE_PX, : cols * TILE_PX]
	         .reshape(rows, TILE_PX, cols, TILE_PX).swapaxes(1, 2).reshape(-1, TILE_PX, TILE_PX))
	means = tiles.mean(axis=(1, 2))
	lit = means >= 1.0
	tiles = tiles[lit] / means[lit][:, None, None]
	detail = tiles.std(axis=(1, 2)) >= DETAIL_CONTRAST
	if int(detail.sum()) < MIN_DETAIL_TILES:
		return None
	t = tiles[detail]
	laplacian = t[:, :-2, 1:-1] + t[:, 2:, 1:-1] + t[:, 1:-1, :-2] + t[:, 1:-1, 2:] - 4.0 * t[:, 1:-1, 1:-1]
	return round(float(np.percentile(laplacian.var(axis=(1, 2)), SHARPEST_PERCENTILE)), 6)


def score_image(master) -> Optional[float]:
	"""The sharpness score of a captured master; None when it has no detail or cannot be read, never an error."""
	try:
		source = _source(Path(master))
		if source is None:
			return None
		return score_grey(_reduced_grey(source))
	except Exception as exc:
		logger.warning(f"Scoring the sharpness of {Path(master).name} failed: {exc!r}")
		return None


def less_sharp(score: Optional[float], earlier: Sequence[float]) -> Optional[float]:
	"""The baseline (the median of `earlier`) when `score` is below LESS_SHARP_FRACTION of it; otherwise None.

	None too when there is no score, or fewer than MIN_EARLIER earlier scores.
	"""
	if score is None or len(earlier) < MIN_EARLIER:
		return None
	baseline = median(earlier)
	return baseline if score < LESS_SHARP_FRACTION * baseline else None


def _earlier_scores(db: Session, volume_id: int, role: str, exclude_ids: Iterable[int],
                    since) -> List[float]:
	"""The scores of the volume's current earlier pictures by this role, oldest first, from `since` when it is given."""
	from app.models.record import Record, RecordImage

	query = (
		db.query(RecordImage.sharpness)
		.join(Record, Record.id == RecordImage.record_id)
		.filter(
			Record.volume_id == volume_id,
			RecordImage.role == role,
			RecordImage.is_current.is_(True),
			RecordImage.sharpness.isnot(None),
		)
	)
	excluded = [i for i in exclude_ids if i is not None]
	if excluded:
		query = query.filter(RecordImage.id.notin_(excluded))
	if since is not None:
		query = query.filter(RecordImage.created_at >= since)
	return [row[0] for row in query.order_by(RecordImage.created_at, RecordImage.id).all()]


def warnings_of(db: Session, record, images: Dict[str, object], setup_confirmed_at) -> Tuple[List[dict], bool]:
	"""The capture's sharpness warnings, and whether one of them is new.

	`images` maps each role of this capture to its new RecordImage, already
	flushed with its score. `setup_confirmed_at` is when the operator last
	confirmed the cameras' pages (None when it is not known). A record in no
	volume has none.
	"""
	if record.volume_id is None:
		return [], False
	since = _naive_utc(setup_confirmed_at)
	new_ids = [getattr(img, "id", None) for img in images.values()]
	warnings: List[dict] = []
	new = False
	for role in ("left", "right", "single"):
		img = images.get(role)
		if img is None:
			continue
		earlier = _earlier_scores(db, record.volume_id, role, new_ids, since)
		baseline = less_sharp(img.sharpness, earlier)
		if baseline is None:
			continue
		warnings.append({"kind": SHARPNESS, "role": role, "score": img.sharpness, "baseline": round(baseline, 6)})
		had = bool(earlier) and less_sharp(earlier[-1], earlier[:-1]) is not None
		new = new or not had
	return warnings, new
