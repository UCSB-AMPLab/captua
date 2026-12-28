"""Whether a captured page runs out of its photo, and the warning drawn from it.

A page that reaches the edge of the photo may be cut off, and nothing can
restore what the camera did not take. After each page capture the photo is
read once, reduced, and its edges are looked at (warnings_of).

The measure. The photo is read as the sharpness score reads it
(app.core.sharpness): the master, or a RAW master's `_preview.jpg`, in grey,
EDGE_PX on its long side, turned upright by the image's rotate_deg. Otsu's
threshold divides its grey levels into a dark class, the background, and a
light one, and the page is the light area joined to the middle of the
photo: a reflection on the glass or the lip of the cradle, apart from the
page, does not count. Along each edge of the photo, a strip STRIP_PX deep is
page where every pixel of its depth is page; the measure of the edge is
its longest run of page, as a fraction of the whole edge (page_runs). An edge
with a run of MIN_RUN or more is one the page reaches.

What is looked at depends on the image's role (record_images.role):

- "left" and "right", the pages of an opening: the top, the bottom, and the
  outer edge, which is the left edge of a left page and the right edge of a
  right one. The inner edge is left out, because the facing page is normally
  in view there, and so is the third of the top and bottom edges nearest to
  it. A photo wider than it is tall after the rotation is not judged: the
  camera's orientation is not set, and its edges cannot be named.
- "single", one camera: the middle third of the top and of the bottom, and
  the two sides only when the page reaches both, since a facing page may be
  in view on either side.

Nothing is judged when the page cannot be told from its background: when
the dark class is not dark (MAX_BACKGROUND) or not far from the light one
(MIN_CONTRAST), when less than MIN_BACKGROUND_BORDER of the photo's
border is dark, as on a light table, or when a page fills the photo, or
when less than MIN_PAGE_CENTRE of the middle of the photo is light, as with
a dark cover. Nor from a photo that cannot be read.

The warning, {"kind": "page_edge", "role": ..., "edges": [...]}, with edges
among "top", "bottom", "outer" and "sides", is stored with the focal length
warnings, on the record (records.focal_length_warnings), and shares their
notice, their dismissal and the 409 focal_length_notice_open. A notice is
raised when the warning is new: when the camera's previous current picture
in the volume, taken since the operator last confirmed the cameras' pages,
did not have it for the same edges. So a volume framed too tightly raises
one notice, and every one of its records keeps the flag. When the pages of a
volume are exchanged (app.core.page_exchange) the warning is dropped: the
edges that were looked at are not those of the other page.

Version: 0.5.2
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

PAGE_EDGE = "page_edge"
TOP, BOTTOM, OUTER, SIDES = "top", "bottom", "outer", "sides"

# The long side, in pixels, of the grey copy the edges are looked at on.
EDGE_PX = 600
# The depth of the strip along each edge, in pixels of the grey copy.
STRIP_PX = 3
# A break in a run of page this long or shorter, in pixels, is ignored: a
# line of writing or a worm hole at the edge.
MAX_GAP_PX = 2
# The page reaches an edge when it covers this fraction of it, in one run.
# Set in December 2026 from 106 photos taken by two units with Canon EOS
# cameras: at most 0.01 of the outer edge on the unit whose pages were
# whole, and at least 0.08 on the unit whose book ran out of the frame.
MIN_RUN = 0.05
# The mean grey level of the background, at most, and the distance from it
# to the mean of the page, at least. On those photos: 9 to 22, and 116 or more.
MAX_BACKGROUND = 60
MIN_CONTRAST = 60
# The background must cover this fraction of the photo's border, or more.
MIN_BACKGROUND_BORDER = 0.1
# The middle of the photo, this fraction of its width and height, and how
# much of it must be light for the light area there to be the page.
CENTRE = 0.2
MIN_PAGE_CENTRE = 0.5


def _upright_grey(master, rotate_deg: Optional[int]):
	"""The photo in grey and upright, EDGE_PX on its long side (or smaller when it is); None when it is not there."""
	import numpy as np
	from PIL import Image

	from app.core.sharpness import _source

	source = _source(Path(master))
	if source is None:
		return None
	with Image.open(source) as img:
		img.draft("L", (EDGE_PX, EDGE_PX))
		grey = img.convert("L")
	grey.thumbnail((EDGE_PX, EDGE_PX))
	# rotate_deg is clockwise from the stored pixels; Pillow turns counterclockwise.
	if rotate_deg:
		grey = grey.rotate(-rotate_deg, expand=True)
	return np.asarray(grey)


def _page_mask(grey):
	"""Which pixels are page, by Otsu's threshold; None when the page cannot be told from its background."""
	import cv2
	import numpy as np

	counts = np.bincount(grey.ravel(), minlength=256).astype(np.float64)
	share = np.cumsum(counts) / counts.sum()
	moment = np.cumsum(counts * np.arange(256)) / counts.sum()
	inside = (share > 0) & (share < 1)
	if not inside.any():
		return None
	between = np.zeros(256)
	between[inside] = (moment[-1] * share[inside] - moment[inside]) ** 2 / (share[inside] * (1 - share[inside]))
	level = int(np.argmax(between))
	background = moment[level] / share[level]
	page = (moment[-1] - moment[level]) / (1 - share[level])
	if background > MAX_BACKGROUND or page - background < MIN_CONTRAST:
		return None
	mask = grey > level
	border = np.concatenate([mask[0], mask[-1], mask[:, 0], mask[:, -1]])
	if 1 - border.mean() < MIN_BACKGROUND_BORDER:
		return None
	height, width = mask.shape
	middle = (slice(int(height * (1 - CENTRE) / 2), int(height * (1 + CENTRE) / 2)),
	          slice(int(width * (1 - CENTRE) / 2), int(width * (1 + CENTRE) / 2)))
	if mask[middle].mean() < MIN_PAGE_CENTRE:
		return None
	_, areas = cv2.connectedComponents(mask.astype(np.uint8), connectivity=4)
	inside = areas[middle]
	return areas == np.bincount(inside[inside > 0]).argmax()


def _longest_run(line) -> int:
	"""The longest run of True in `line`, over breaks of MAX_GAP_PX or less."""
	best = start = 0
	end = None
	for i, page in enumerate(line):
		if not page:
			continue
		if end is None or i - end > MAX_GAP_PX + 1:
			start = i
		end = i
		best = max(best, end - start + 1)
	return best


def page_runs(grey, role: str) -> Optional[Dict[str, float]]:
	"""How much of each edge the page covers, in one run, by the edge's name; None when the photo is not judged."""
	height, width = grey.shape
	if min(height, width) < 10 * STRIP_PX:
		return None
	if role in ("left", "right") and width > height:
		return None
	mask = _page_mask(grey)
	if mask is None:
		return None
	top, bottom = mask[:STRIP_PX].all(axis=0), mask[-STRIP_PX:].all(axis=0)
	left, right = mask[:, :STRIP_PX].all(axis=1), mask[:, -STRIP_PX:].all(axis=1)
	third = width // 3
	if role == "single":
		return {TOP: _longest_run(top[third:width - third]) / width,
		        BOTTOM: _longest_run(bottom[third:width - third]) / width,
		        SIDES: min(_longest_run(left), _longest_run(right)) / height}
	away_from_spine = slice(0, width - third) if role == "left" else slice(third, width)
	return {TOP: _longest_run(top[away_from_spine]) / width, BOTTOM: _longest_run(bottom[away_from_spine]) / width,
	        OUTER: _longest_run(left if role == "left" else right) / height}


def edges_reached(master, rotate_deg: Optional[int], role: str) -> List[str]:
	"""The edges of the photo the page reaches; none when it is not judged or cannot be read, never an error."""
	try:
		grey = _upright_grey(master, rotate_deg)
		runs = page_runs(grey, role) if grey is not None else None
	except Exception as exc:
		logger.warning(f"Looking at the page edges of {Path(master).name} failed: {exc!r}")
		return []
	return [edge for edge, run in (runs or {}).items() if run >= MIN_RUN]


def _previous_edges(db: Session, volume_id: int, role: str, exclude_ids: Iterable[int], since) -> List[str]:
	"""The edges named by the flag of the camera's previous current picture in the volume."""
	from app.models.record import Record, RecordImage

	query = (
		db.query(Record.focal_length_warnings)
		.join(RecordImage, RecordImage.record_id == Record.id)
		.filter(Record.volume_id == volume_id, RecordImage.role == role, RecordImage.is_current.is_(True))
	)
	excluded = [i for i in exclude_ids if i is not None]
	if excluded:
		query = query.filter(RecordImage.id.notin_(excluded))
	if since is not None:
		query = query.filter(RecordImage.created_at >= since)
	row = query.order_by(RecordImage.created_at.desc(), RecordImage.id.desc()).first()
	for warning in (row[0] if row else None) or []:
		if warning.get("kind") == PAGE_EDGE and warning.get("role") == role:
			return list(warning.get("edges") or [])
	return []


def warnings_of(db: Session, record, images: Dict[str, object], setup_confirmed_at) -> Tuple[List[dict], bool]:
	"""The capture's page edge warnings, and whether one of them is new.

	`images` maps each role of this capture to its new RecordImage, already
	flushed. `setup_confirmed_at` is when the operator last confirmed the
	cameras' pages (None when it is not known). A record in no volume has
	none.
	"""
	from app.core.sharpness import _naive_utc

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
		edges = edges_reached(img.file_path, img.rotate_deg, role)
		if not edges:
			continue
		warnings.append({"kind": PAGE_EDGE, "role": role, "edges": edges})
		new = new or not set(edges) <= set(_previous_edges(db, record.volume_id, role, new_ids, since))
	return warnings, new
