"""
The names the volume layout migration (app.core.volume_layout) gives a
master whose name is taken where it is going: the free `<stem>_img<image
id>` name (_free_name), the check made just before the move (_taken_late),
the names freed masters keep (_reserved_now), and the rename of a taken
master written into the journal first (_rename_taken).

Its tests are in backend/tests/unit (test_volume_layout_*.py and the others that import
app.core.volume_layout); run them with pytest from backend/.

Version: 0.5.0
"""

import itertools
import logging
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from app.core.paths import is_raw_suffix, preview_sidecar_of, raw_sidecar_of
from app.core.stored_names import JOURNAL_VOLUME_ID
from app.core.volume_layout_journal import JOURNAL_VERSION, write_layout_journal
from app.core.volume_layout_plan import _freed_paths, _listdir, _owners, _suffixed_stems

logger = logging.getLogger("app.core.volume_layout")


def _taken_in(directory: Path, name: str) -> bool:
    """True if `directory` holds an entry whose name casefolds to `name`'s."""
    folded = name.casefold()
    return any(p.name.casefold() == folded for p in _listdir(directory))


def _free_name(e: dict, src: Path, dst: Path, reserved: Optional[Set[str]] = None) -> Tuple[Path, List[Path]]:
    """A name in dst's directory for a master whose planned name was taken after planning, and what took the others.

    For a RAW master the name its sidecar would take in `previews/` must be
    free too. A name is taken by any entry, a directory included. Returns
    (the name, the files found at every name passed over,
    `dst` included: masters, and previews for a RAW master), the files
    resolved and listed by their names on disk, which may differ in case.
    A name in `reserved` (casefolded resolved paths: freed files, which have
    no file on disk) is taken too.
    """
    taken: List[Path] = []
    raw = is_raw_suffix(src)
    reserved = reserved or set()
    carries_raw = bool(e.get("raw_from"))
    for stem in [dst.stem] + list(itertools.islice(_suffixed_stems(src.stem, e["image_id"]), 10000)):
        cand = dst.with_name(f"{stem}{src.suffix}")
        sidecar = preview_sidecar_of(cand)
        buffer = raw_sidecar_of(cand)
        # Any entry takes a name, a directory included; only files are
        # listed for the report, which names files no row references.
        if (not _taken_in(cand.parent, cand.name) and not (raw and _taken_in(sidecar.parent, sidecar.name))
                and not (carries_raw and _taken_in(buffer.parent, buffer.name))
                and str(cand).casefold() not in reserved
                and not (raw and str(sidecar).casefold() in reserved)):
            return cand, taken
        taken.extend(_entries_named(cand.parent, cand.name) + (_entries_named(sidecar.parent, sidecar.name) if raw else [])
                     + (_entries_named(buffer.parent, buffer.name) if carries_raw else []))
    raise AssertionError("unreachable")


def _taken_late(e: dict, dst: Path, reserved: Set[str]) -> bool:
    """Whether a freed master's planned name was taken after planning: by a file, or another freed row's reservation.

    For a RAW master, its preview's name in `previews/` too, unless the file
    there is the entry's own preview, already moved by an interrupted run.
    """
    if dst.exists() or (str(dst).casefold() in reserved and str(dst) != e["file_path"]):
        return True
    if is_raw_suffix(dst):
        side = preview_sidecar_of(dst)
        own = bool(e["sidecar_from"]) and Path(e["sidecar_to"]) == side and not Path(e["sidecar_from"]).exists()
        if side.exists() and not own:
            return True
    return False


def _placed_this_run(report: dict) -> Set[Path]:
    """Every file this run has moved or pointed a row at so far, resolved: masters, sidecars, thumbnails."""
    out: Set[Path] = set()
    for key in ("moved", "adopted", "sidecars_moved", "thumbnails_moved"):
        for item in report[key]:
            try:
                out.add(Path(item["to"]).resolve())
            except (KeyError, OSError, TypeError):
                continue
    return out


def _entries_named(directory: Path, name: str) -> List[Path]:
    """The files in `directory` whose names casefold to `name`'s, resolved."""
    folded = name.casefold()
    return [p.resolve() for p in _listdir(directory) if p.name.casefold() == folded and p.is_file()]


def _reserved_now(db: Session, report: dict, cache: Dict[str, Set[str]]) -> Set[str]:
    """Freed names, casefolded: the committed rows', and those this run has pointed rows at."""
    if "db" not in cache:
        cache["db"] = {str(p).casefold() for p in _freed_paths(db)}
    out = set(cache["db"])
    for m in report["freed_paths_moved"]:
        out.add(str(Path(m["to"])).casefold())
        if is_raw_suffix(Path(m["to"])):
            out.add(str(preview_sidecar_of(Path(m["to"]))).casefold())
    return out


def _rename_taken(db: Session, root: Path, batch: dict, e: dict, src: Path, dst: Path, freed: bool, report: dict,
                  cache: Dict[str, Set[str]]) -> Path:
    """Give an entry whose planned name was taken the next free name (_free_name), and journal it before it moves.

    The files no row references found at the names passed over are logged
    and reported under "left_unreferenced".
    """
    new_dst, taken = _free_name(e, src, dst, _reserved_now(db, report, cache))
    logger.warning(f"Volume layout: {dst} was taken after planning; "
                   f"{'pointing freed' if freed else 'moving'} {src} to {new_dst}")
    # Only files no row references are strays: one a row names (a
    # master written since the plan, or a pending journal's) is that
    # row's, and so is every file this run has already put in place.
    # Those rows are not in the database yet: the batch commits at
    # its end and the session does not autoflush.
    owned = (set(_owners(db)) | _placed_this_run(report)) if taken else set()
    for f in taken:
        if f in owned or str(f) in report["left_unreferenced"]:
            continue
        logger.warning(f"Volume layout: {f} took a name image {e['image_id']}'s master was planned to "
                       "take, after planning, and is left where it is")
        report["left_unreferenced"].append(str(f))
    e["to"] = str(new_dst)
    if e["sidecar_from"]:
        e["sidecar_to"] = str(preview_sidecar_of(new_dst))
    if e.get("raw_from"):
        e["raw_to"] = str(raw_sidecar_of(new_dst))
    write_layout_journal({"version": JOURNAL_VERSION, "root": str(root),
                          JOURNAL_VOLUME_ID: batch[JOURNAL_VOLUME_ID], "entries": batch["entries"]})
    return new_dst
