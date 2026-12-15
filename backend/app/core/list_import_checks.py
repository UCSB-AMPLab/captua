"""
This module deals with reading a digitisation list file and checking it
against the exchange contract (1.1, artefact 1), before anything is written:
the strict JSON read (parse_list_file), the envelope (check_envelope), and
each item's reference code, stem, title, dates and sequence (_check_item),
with the reason codes a reject carries (REASONS).

The import that uses these checks is app.core.list_import, and the files it
keeps are app.core.list_import_files.

Its tests are in backend/tests/unit (test_list_import.py,
test_list_import_characterization.py, test_list_import_lone_surrogates.py,
test_reference_code_is_the_stem.py); run them with pytest from backend/.

Version: 0.5.0
"""

from __future__ import annotations

import json
import math
import re
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any, Optional

from app.core import project_names
from app.core.paths import project_dir_name
from app.models.project import Project
from app.models.volume import FILENAME_STEM_MAX_LENGTH, FILENAME_STEM_PATTERN, Volume


# Whether a value lies in the testing space's namespace (app.core.project_names),
# which no real volume's reference code, stem or name ever does.
_in_reserved_namespace = project_names.in_reserved_namespace

CONTRACT_NAME = "fisqua-captua-exchange"
LIST_KIND = "digitisation-list"
SUPPORTED_MAJOR_VERSION = "1"

# The item fields that have a column; everything else goes under `fisqua`.
MAPPED_ITEM_FIELDS = frozenset({"referenceCode", "filenameStem", "title", "dates", "sequence"})
# The `dates` subfields that have a column; any other goes under fisqua.dates.
MAPPED_DATES_FIELDS = frozenset({"display", "start", "end"})

# Column widths the values must fit (app/models/volume.py, project.py).
_NAME_MAX_LENGTH = Volume.__table__.columns["name"].type.length
_EXTERNAL_ID_MAX_LENGTH = Volume.__table__.columns["external_id"].type.length
_DATE_MAX_LENGTH = Volume.__table__.columns["date"].type.length
_PROJECT_NAME_MAX_LENGTH = Project.__table__.columns["name"].type.length

# volumes.sequence is an Integer, which is int4 on Postgres.
_SEQUENCE_MIN, _SEQUENCE_MAX = -(2**31), 2**31 - 1

_STEM_RE = re.compile(FILENAME_STEM_PATTERN)
# date.fromisoformat also takes forms such as 17900101; the contract's dates
# are ISO calendar dates written out in full.
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Reason codes in a reject, with the message that goes beside each.
REASONS = {
    "item_not_an_object": "The item is not a JSON object.",
    "missing_reference_code": "The item has no referenceCode.",
    "invalid_reference_code": f"The referenceCode is not a string of at most {_EXTERNAL_ID_MAX_LENGTH} characters.",
    "reference_code_padded": "The referenceCode begins or ends with whitespace.",
    "reference_code_duplicated_in_list": "An earlier item in this list has the same referenceCode.",
    "missing_filename_stem": "The item has no filenameStem.",
    "filename_stem_not_a_slug": "The filenameStem is not lowercase letters and digits separated by single hyphens.",
    "filename_stem_too_long": f"The filenameStem is longer than {FILENAME_STEM_MAX_LENGTH} characters.",
    "filename_stem_differs_from_reference_code": "The filenameStem is not the same as the referenceCode.",
    "filename_stem_duplicated_in_list": "An earlier item in this list has the same filenameStem.",
    "missing_title": "The item has no title.",
    "invalid_title": f"The title is not a string of at most {_NAME_MAX_LENGTH} characters.",
    "invalid_dates": (
        f"The dates are not an object whose display is a string of at most {_DATE_MAX_LENGTH} "
        "characters and whose start and end are ISO dates (YYYY-MM-DD) or null."
    ),
    "end_date_before_start": "The end date is before the start date.",
    "invalid_sequence": f"The sequence is not an integer from {-(2**31)} to {2**31 - 1}.",
    "reference_code_on_unit": "A volume on this unit already has this referenceCode.",
    "filename_stem_on_unit": "A volume on this unit already has this filenameStem.",
    "refused_by_database": "The database refused the volume.",
    "filename_stem_is_project_directory": "The filenameStem is the directory name of a project on this unit.",
    "filename_stem_directory_occupied": (
        "A directory named as the filenameStem already holds files on this unit, and no volume's files "
        "are ever merged into it."
    ),
    "filename_stem_held_offsite": (
        "Images are stored offsite under this filenameStem, so it cannot be given to a new volume."
    ),
    "mode_changed": "Someone changed the unit's mode during the import, so Captua did not create the volume.",
    "reference_code_reserved": (
        "The referenceCode begins with a prefix kept for the testing space, in some capitals or accents. "
        "A list's volumes are real work."
    ),
    "filename_stem_reserved": (
        "The filenameStem begins with a prefix kept for the testing space. A list's volumes are real work."
    ),
    "title_reserved": (
        "The title begins with a prefix kept for the testing space, in some capitals or accents, and a "
        "list's volumes are real work."
    ),
    "testing_space_refused": "The volume would put testing and real work together.",
}


class ListRefused(Exception):
    """The file as a whole cannot be imported; nothing has been written."""


class ListUnreadable(Exception):
    """The file cannot be read as one strict JSON document; nothing has been written."""


class _DuplicateKey(ValueError):
    pass


def _refuse_constant(name: str):
    # json accepts NaN, Infinity and -Infinity, which are not JSON (RFC 8259).
    raise ListUnreadable(f"The file is not valid JSON: it contains {name}, which JSON does not allow.")


NUMBER_TOO_LARGE_MESSAGE = "The file contains a number too large to read."


def _finite_float(text: str) -> float:
    # json reads 1e400 as inf, which json.dumps then writes as the bare word
    # Infinity: not JSON, in custom_attributes or in any response.
    value = float(text)
    if not math.isfinite(value):
        raise ListUnreadable(NUMBER_TOO_LARGE_MESSAGE)
    return value


def _float_sized_int(text: str) -> int:
    # An integer beyond a float's range reads back as Infinity in a
    # JavaScript consumer; one past the digit limit raises ValueError here.
    value = int(text)
    try:
        float(value)
    except OverflowError:
        raise ListUnreadable(NUMBER_TOO_LARGE_MESSAGE)
    return value


def _refuse_duplicate_keys(pairs):
    # A key given twice in one object is read by json as its last value,
    # silently; a file whose first `version` was 2.0 would pass as 1.1.
    obj = {}
    for key, value in pairs:
        if key in obj:
            shown = key if len(key) <= 120 else key[:120] + "..."
            # Echoed in the 400: a lone surrogate in it is escaped, so the
            # response can be encoded.
            raise _DuplicateKey(shown.encode("utf-8", "backslashreplace").decode("utf-8"))
        obj[key] = value
    return obj


def _holds_lone_surrogate(document: Any) -> bool:
    """Whether any key or string in the parsed document holds a code point from U+D800 to U+DFFF.

    json.loads joins an escaped surrogate pair into one character, so only
    a lone surrogate is left in a string. Walked without recursion.
    """
    stack = [document]
    while stack:
        value = stack.pop()
        if isinstance(value, str):
            if any("\ud800" <= ch <= "\udfff" for ch in value):
                return True
        elif isinstance(value, dict):
            stack.extend(value.keys())
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)
    return False


def parse_list_file(raw: bytes) -> Any:
    """Decode an uploaded list as strict UTF-8 JSON, or raise ListUnreadable.

    A UTF-8 byte order mark is accepted. Refused: bytes that are not UTF-8;
    text that is not JSON, including a number beyond Python's digit limit
    and nesting deep enough to exhaust the recursion limit; NaN, Infinity
    and -Infinity; a key repeated within one object, at any depth; and a key
    or string holding a lone surrogate, which json accepts as an escape
    (`\\ud800`) but no UTF-8 encoder writes; and a number whose value a
    float cannot hold, such as 1e400. Nothing is written before this
    returns.
    """
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ListUnreadable("The file is not UTF-8 text.")
    try:
        document = json.loads(text, parse_constant=_refuse_constant,
                              parse_float=_finite_float, parse_int=_float_sized_int,
                              object_pairs_hook=_refuse_duplicate_keys)
    except _DuplicateKey as exc:
        raise ListUnreadable(f"The file is not valid for import: the key {str(exc)!r} appears twice in one object.")
    except RecursionError:
        raise ListUnreadable("The file is not valid JSON that can be read: it is nested too deeply.")
    except json.JSONDecodeError as exc:
        raise ListUnreadable(f"The file is not valid JSON: {exc}")
    except ValueError:
        # The integer-conversion digit limit (sys.set_int_max_str_digits),
        # whose own text names interpreter settings an operator cannot use.
        raise ListUnreadable(NUMBER_TOO_LARGE_MESSAGE)
    if _holds_lone_surrogate(document):
        raise ListUnreadable(
            "The file is not valid for import: a string in it holds an escaped lone surrogate "
            "(such as \\ud800), which is not a character and cannot be stored."
        )
    return document
LIST_NAME_RESERVED_MESSAGE = (
    "The list name begins with a prefix kept for the testing space, in some capitals or accents. "
    "A list is real work: rename the list."
)


def _major_version(version: Any) -> Optional[str]:
    if not isinstance(version, str):
        return None
    major = version.split(".", 1)[0]
    return major if major.isdigit() else None


def _refuse_other_contract(document: dict) -> None:
    """ListRefused for a file whose contract, kind or major version is not the one this importer reads."""
    if document.get("contract") != CONTRACT_NAME:
        raise ListRefused(f"The file's contract is not {CONTRACT_NAME}.")
    if document.get("kind") != LIST_KIND:
        raise ListRefused(f"The file's kind is not {LIST_KIND}.")
    if _major_version(document.get("version")) != SUPPORTED_MAJOR_VERSION:
        raise ListRefused(
            f"The file's contract version is not {SUPPORTED_MAJOR_VERSION}.x; "
            "this unit reads major version 1 only."
        )


def _list_id(document: dict) -> str:
    """The envelope's id in canonical UUID form, or ListRefused."""
    raw_id = document.get("id")
    try:
        list_id = str(uuid.UUID(raw_id)) if isinstance(raw_id, str) else None
    except ValueError:
        list_id = None
    if list_id is None:
        raise ListRefused("The file's id is not a UUID.")
    return list_id


def _list_name(document: dict) -> str:
    """The list's name as the file gives it, or ListRefused when no project can be named after it."""
    meta = document.get("list")
    name = meta.get("name") if isinstance(meta, dict) else None
    if not isinstance(name, str) or not name.strip():
        raise ListRefused("The file has no list name, which the project is named after.")
    if "\x00" in name:
        # Postgres text cannot hold NUL; psycopg refuses it at the insert.
        raise ListRefused("The list name contains a NUL character.")
    if len(_project_name(name)) > _PROJECT_NAME_MAX_LENGTH:
        raise ListRefused(f"The list name is longer than {_PROJECT_NAME_MAX_LENGTH} characters.")
    # The project a list makes is real work, so its name never lies in the
    # testing space's namespace (app.core.project_names), and it names a
    # directory under the projects root.
    if project_names.in_reserved_namespace(_project_name(name)):
        raise ListRefused(LIST_NAME_RESERVED_MESSAGE)
    if not project_dir_name(_project_name(name)):
        raise ListRefused(project_names.PROJECT_NAME_INVALID_MESSAGE)
    return name


def check_envelope(document: Any) -> tuple[str, str, list]:
    """Refuse a file that is not a digitisation list this importer reads.

    Returns the list id (canonical UUID form), the list name and the items.
    Unknown envelope fields are ignored. The id is required because the
    report is named by it; the name, because the project is.
    """
    if not isinstance(document, dict):
        raise ListRefused("The file is not a JSON object.")
    _refuse_other_contract(document)
    list_id = _list_id(document)
    name = _list_name(document)
    items = document.get("items")
    if not isinstance(items, list):
        raise ListRefused("The file's items are not a list.")
    return list_id, name, items


def _reference_code(item: dict) -> Any:
    """The item's referenceCode exactly as the file gives it; a blank string counts as missing.

    A code is never stripped: codes are exchanged as Fisqua canonicalises
    them, and Captua never modifies one, so a padded code is a reject
    (reference_code_padded), not a code to tidy.
    """
    code = item.get("referenceCode")
    if isinstance(code, str) and not code.strip():
        return None
    return code


def stem_is_well_formed(stem: Any) -> bool:
    """Whether `stem` passes the stem checks of _check_item: a slug of at most FILENAME_STEM_MAX_LENGTH.

    Matched against the whole string, so a trailing newline, which `$`
    accepts, does not pass.
    """
    return isinstance(stem, str) and len(stem) <= FILENAME_STEM_MAX_LENGTH and _STEM_RE.fullmatch(stem) is not None


def _parse_date(value: Any) -> tuple[bool, Optional[date]]:
    if value is None:
        return True, None
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value):
        return False, None
    try:
        return True, date.fromisoformat(value)
    except ValueError:
        return False, None


def _first_positions(items: list, key) -> dict:
    """value -> 1-based position of its first item, for string values of `key(item)`."""
    first: dict = {}
    for position, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        value = key(item)
        if isinstance(value, str) and value not in first:
            first[value] = position
    return first


def _check_item(position: int, item: Any, first_code: dict, first_stem: dict) -> tuple[Optional[str], dict]:
    """The reject reason for an item, or None and the volume's column values.

    Checks run in a fixed order and the first failure is the reason given:
    the reference code's checks (its place in the testing namespace among
    them, reference_code_reserved), then the stem's format and length and
    namespace, then
    that the stem equals the code, then the stem's duplicate in the list,
    then the title, dates and sequence, each group in its own function.
    The checks against volumes already on the unit come after this, in
    _import_items, since they read the database.
    """
    if not isinstance(item, dict):
        return "item_not_an_object", {}
    code = _reference_code(item)
    stem = item.get("filenameStem")
    title = item.get("title")
    reason = (_code_reason(position, code, first_code)
              or _stem_reason(position, stem, code, first_stem)
              or _title_reason(title))
    if reason is not None:
        return reason, {}
    reason, dates = _dates(item.get("dates"))
    if reason is not None:
        return reason, {}
    sequence = item.get("sequence")
    if not _is_sequence(sequence):
        return "invalid_sequence", {}

    fisqua = {k: v for k, v in item.items() if k not in MAPPED_ITEM_FIELDS}
    unmapped_dates = {k: v for k, v in dates.fields.items() if k not in MAPPED_DATES_FIELDS}
    if unmapped_dates:
        fisqua["dates"] = unmapped_dates
    return None, {
        "external_id": code,
        "filename_stem": stem,
        "name": title,
        "date": dates.display,
        "date_start": dates.start,
        "date_end": dates.end,
        "sequence": sequence,
        "custom_attributes": json.dumps({"fisqua": fisqua}, ensure_ascii=False),
    }


def _code_reason(position: int, code: Any, first_code: dict) -> Optional[str]:
    """Why the item's referenceCode (as _reference_code reads it) is refused, or None."""
    if code is None:
        return "missing_reference_code"
    # NUL anywhere in a text column is refused by Postgres (psycopg raises
    # DataError at the insert), so it is a reject here, before the database.
    if not isinstance(code, str) or len(code) > _EXTERNAL_ID_MAX_LENGTH or "\x00" in code:
        return "invalid_reference_code"
    if code != code.strip():
        return "reference_code_padded"
    if first_code.get(code) != position:
        return "reference_code_duplicated_in_list"
    # A list's volumes are real work, so no code lies in the testing
    # namespace, in any capitals, accents or width.
    if _in_reserved_namespace(code):
        return "reference_code_reserved"
    return None


def _stem_reason(position: int, stem: Any, code: str, first_stem: dict) -> Optional[str]:
    """Why the item's filenameStem is refused, its own form first, then against the code; or None."""
    if stem is None or stem == "":
        return "missing_filename_stem"
    if not isinstance(stem, str) or not _STEM_RE.fullmatch(stem):
        return "filename_stem_not_a_slug"
    if len(stem) > FILENAME_STEM_MAX_LENGTH:
        return "filename_stem_too_long"
    if _in_reserved_namespace(stem):
        return "filename_stem_reserved"
    # The stem is the volume's reference code, unchanged (contract 1.1 §8,
    # ruled 2026-10-23). Checked after the stem's own format, so a stem that
    # is not a slug or is too long is reported as that.
    if stem != code:
        return "filename_stem_differs_from_reference_code"
    # With the stem equal to the code, a stem repeated in the list has a
    # repeated code too, which is reported above; this check, and the
    # stem-on-unit check in _import_items, cover a stem held without that code.
    if first_stem.get(stem) != position:
        return "filename_stem_duplicated_in_list"
    return None


def _title_reason(title: Any) -> Optional[str]:
    """Why the item's title is refused, or None."""
    if title is None or (isinstance(title, str) and not title.strip()):
        return "missing_title"
    if not isinstance(title, str) or len(title) > _NAME_MAX_LENGTH or "\x00" in title:
        return "invalid_title"
    # The title is the volume's name, and a real volume's name never lies
    # in the testing namespace (app.models.volume).
    if _in_reserved_namespace(title):
        return "title_reserved"
    return None


@dataclass
class _Dates:
    """An item's `dates` as the file gives them ({} for none), with the display, start and end read."""

    fields: dict
    display: Optional[str] = None
    start: Optional[date] = None
    end: Optional[date] = None


def _dates(dates: Any) -> tuple[Optional[str], Optional[_Dates]]:
    """(None, the dates read) for an item's `dates`, or (the reject reason, None)."""
    if dates is None:
        dates = {}
    if not isinstance(dates, dict):
        return "invalid_dates", None
    display = dates.get("display")
    if display is not None and (
        not isinstance(display, str) or len(display) > _DATE_MAX_LENGTH or "\x00" in display
    ):
        return "invalid_dates", None
    ok_start, start = _parse_date(dates.get("start"))
    ok_end, end = _parse_date(dates.get("end"))
    if not (ok_start and ok_end):
        return "invalid_dates", None
    if start is not None and end is not None and end < start:
        return "end_date_before_start", None
    return None, _Dates(dates, display, start, end)


def _is_sequence(sequence: Any) -> bool:
    """Whether an item's sequence is None or an int4 integer; bool is an int subclass, and true is not a sequence."""
    return sequence is None or (
        not isinstance(sequence, bool) and isinstance(sequence, int)
        and _SEQUENCE_MIN <= sequence <= _SEQUENCE_MAX
    )


# The list name as a project is stored under (app.core.project_names).
_project_name = project_names.stored_name
