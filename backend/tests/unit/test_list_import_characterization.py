"""This suite pins what the digitisation list import accepts and refuses, message for message.

app.core.list_import implements the exchange contract with Fisqua: a
refused envelope answers with one message, and a refused item with one
reason code, the first its checks find in a fixed order. These tables give
each envelope and item the exact message or reason the import gives today,
and for an accepted item the exact column values, `custom_attributes` byte
for byte, so a restructuring of the checks cannot change either. They also
pin which directories stored_lists reads as lists, and in what order.

    python -m pytest tests/unit/test_list_import_characterization.py

Version: 0.5.0
"""

import datetime
import json

import pytest

from tests.unit.test_list_import import reports_root  # noqa: F401  (fixture)

U = "00000000-0000-4000-8000-0000000000aa"

NOT_A_UUID = "The file's id is not a UUID."
NO_NAME = "The file has no list name, which the project is named after."
VERSION = "The file's contract version is not 1.x; this unit reads major version 1 only."
NOT_A_LIST = "The file's items are not a list."


def _envelope(**changes):
    document = {"contract": "fisqua-captua-exchange", "kind": "digitisation-list", "version": "1.1", "id": U,
                "list": {"name": "Canasta"}, "items": []}
    for key, value in changes.items():
        if value is ...:
            document.pop(key)
        else:
            document[key] = value
    return document


ENVELOPES = [
    ("not_an_object", [1], "The file is not a JSON object."),
    ("contract", _envelope(contract="other"), "The file's contract is not fisqua-captua-exchange."),
    ("no_contract", _envelope(contract=...), "The file's contract is not fisqua-captua-exchange."),
    ("kind", _envelope(kind="capture-manifest"), "The file's kind is not digitisation-list."),
    ("version_2", _envelope(version="2.0"), VERSION),
    ("version_int", _envelope(version=1), VERSION),
    ("version_letters", _envelope(version="v1.0"), VERSION),
    ("version_bare", _envelope(version="1"), (U, "Canasta", 0)),
    ("id_missing", _envelope(id=...), NOT_A_UUID),
    ("id_int", _envelope(id=5), NOT_A_UUID),
    ("id_bad", _envelope(id="not-a-uuid"), NOT_A_UUID),
    ("id_upper", _envelope(id=U.upper()), (U, "Canasta", 0)),
    ("id_braced", _envelope(id="{" + U + "}"), (U, "Canasta", 0)),
    ("list_missing", _envelope(list=...), NO_NAME),
    ("list_str", _envelope(list="Canasta"), NO_NAME),
    ("name_blank", _envelope(list={"name": "  "}), NO_NAME),
    ("name_int", _envelope(list={"name": 3}), NO_NAME),
    ("name_nul", _envelope(list={"name": "a\x00b"}), "The list name contains a NUL character."),
    ("name_long", _envelope(list={"name": "x" * 300}), "The list name is longer than 255 characters."),
    ("name_long_padded", _envelope(list={"name": "  " + "x" * 255 + "  "}), (U, "  " + "x" * 255 + "  ", 0)),
    ("name_reserved", _envelope(list={"name": "Captua-Testing-x"}),
     "The list name begins with a prefix kept for the testing space, in some capitals or accents. "
     "A list is real work: rename the list."),
    ("name_dots", _envelope(list={"name": "..."}),
     "This name gives no directory name: it holds no letter, digit, dot, hyphen or underscore that "
     "Captua can use for the project's directory."),
    ("items_missing", _envelope(items=...), NOT_A_LIST),
    ("items_dict", _envelope(items={}), NOT_A_LIST),
    ("ok", _envelope(items=[1, 2]), (U, "Canasta", 2)),
    ("ok_padded_name", _envelope(list={"name": "  Canasta  ", "notes": "n"}), (U, "  Canasta  ", 0)),
]


@pytest.mark.unit
@pytest.mark.parametrize("document, expected", [c[1:] for c in ENVELOPES], ids=[c[0] for c in ENVELOPES])
def test_each_envelope_is_accepted_or_refused_with_its_message(document, expected):
    from app.core.list_import_checks import ListRefused, check_envelope

    if isinstance(expected, str):
        with pytest.raises(ListRefused) as refused:
            check_envelope(document)
        assert type(refused.value) is ListRefused
        assert str(refused.value) == expected
    else:
        list_id, name, items = check_envelope(document)
        assert (list_id, name, len(items)) == expected
        assert items is document["items"]


def _item(**changes):
    item = {"referenceCode": "co-a-1", "filenameStem": "co-a-1", "title": "Tomo 1"}
    for key, value in changes.items():
        if value is ...:
            item.pop(key)
        else:
            item[key] = value
    return item


def _values(**changes):
    values = {"external_id": "co-a-1", "filename_stem": "co-a-1", "name": "Tomo 1", "date": None,
              "date_start": None, "date_end": None, "sequence": None, "custom_attributes": '{"fisqua": {}}'}
    values.update(changes)
    return values


ITEMS = [
    ("not_an_object", "x", "item_not_an_object"),
    ("no_code", _item(referenceCode=...), "missing_reference_code"),
    ("blank_code", _item(referenceCode="  "), "missing_reference_code"),
    ("code_int", _item(referenceCode=7), "invalid_reference_code"),
    ("code_long", _item(referenceCode="a" * 300, filenameStem="a"), "invalid_reference_code"),
    ("code_nul", _item(referenceCode="co\x00a"), "invalid_reference_code"),
    ("code_padded", _item(referenceCode=" co-a-1"), "reference_code_padded"),
    ("code_duplicated", _item(referenceCode="co-dup", filenameStem="co-dup"), "reference_code_duplicated_in_list"),
    ("code_reserved", _item(referenceCode="Captua-Testing-1", filenameStem="captua-testing-1"),
     "reference_code_reserved"),
    ("no_stem", _item(filenameStem=...), "missing_filename_stem"),
    ("empty_stem", _item(filenameStem=""), "missing_filename_stem"),
    ("stem_int", _item(filenameStem=5), "filename_stem_not_a_slug"),
    ("stem_not_slug", _item(filenameStem="Co_A_1"), "filename_stem_not_a_slug"),
    ("stem_newline", _item(filenameStem="co-a-1\n"), "filename_stem_not_a_slug"),
    ("stem_too_long", _item(referenceCode="a" * 101, filenameStem="a" * 101), "filename_stem_too_long"),
    ("stem_reserved", _item(referenceCode="xcaptua", filenameStem="captua-testing-2"), "filename_stem_reserved"),
    ("stem_differs", _item(filenameStem="co-a-2"), "filename_stem_differs_from_reference_code"),
    ("stem_duplicated", _item(referenceCode="co-s", filenameStem="co-s"), "filename_stem_duplicated_in_list"),
    ("no_title", _item(title=...), "missing_title"),
    ("null_title", _item(title=None), "missing_title"),
    ("blank_title", _item(title=" "), "missing_title"),
    ("title_int", _item(title=3), "invalid_title"),
    ("title_long", _item(title="t" * 300), "invalid_title"),
    ("title_nul", _item(title="a\x00"), "invalid_title"),
    ("title_reserved", _item(title="cáptua-testing-t"), "title_reserved"),
    ("dates_list", _item(dates=[]), "invalid_dates"),
    ("display_int", _item(dates={"display": 1}), "invalid_dates"),
    ("display_long", _item(dates={"display": "d" * 300}), "invalid_dates"),
    ("display_nul", _item(dates={"display": "a\x00"}), "invalid_dates"),
    ("start_bad", _item(dates={"start": "17900101"}), "invalid_dates"),
    ("end_bad", _item(dates={"end": "1790-13-01"}), "invalid_dates"),
    ("start_int", _item(dates={"start": 1790}), "invalid_dates"),
    ("end_before_start", _item(dates={"start": "1790-02-01", "end": "1790-01-01"}), "end_date_before_start"),
    ("sequence_bool", _item(sequence=True), "invalid_sequence"),
    ("sequence_float", _item(sequence=1.0), "invalid_sequence"),
    ("sequence_big", _item(sequence=2**31), "invalid_sequence"),
    ("sequence_small", _item(sequence=-(2**31) - 1), "invalid_sequence"),
    ("two_faults_code_first", _item(referenceCode=" x", filenameStem="BAD", title=None), "reference_code_padded"),
    ("two_faults_title_before_dates", _item(title=None, dates=[]), "missing_title"),
    ("ok_minimal", _item(), _values()),
    ("ok_full", _item(dates={"display": "1790-1791", "start": "1790-01-01", "end": "1791-12-31", "approx": True},
                      sequence=-(2**31), containerPath=["Fondo", "Caja 1"], notes="ñandú", extra={"a": [1, None]}),
     _values(date="1790-1791", date_start=datetime.date(1790, 1, 1), date_end=datetime.date(1791, 12, 31),
             sequence=-2147483648,
             custom_attributes='{"fisqua": {"containerPath": ["Fondo", "Caja 1"], "notes": "ñandú", '
                               '"extra": {"a": [1, null]}, "dates": {"approx": true}}}')),
    ("ok_dates_null", _item(dates=None, sequence=None), _values()),
    ("ok_dates_mapped_only", _item(dates={"display": None, "start": None, "end": "1800-01-01"}, sequence=2**31 - 1),
     _values(date_end=datetime.date(1800, 1, 1), sequence=2147483647)),
]

# Items placed before the one checked, for the duplicate checks.
EARLIER = {
    "code_duplicated": [_item(referenceCode="co-dup", filenameStem="co-dup")],
    "stem_duplicated": [{"referenceCode": "other", "filenameStem": "co-s"}],
}


@pytest.mark.unit
@pytest.mark.parametrize("name, item, expected", ITEMS, ids=[c[0] for c in ITEMS])
def test_each_item_gives_its_reason_or_its_exact_column_values(name, item, expected):
    from app.core.list_import import check_item, first_positions

    items = [*EARLIER.get(name, []), item]
    first_code, first_stem = first_positions(items)
    reason, values = check_item(len(items), item, first_code, first_stem)
    if isinstance(expected, str):
        assert (reason, values) == (expected, {})
    else:
        assert reason is None
        assert values == expected
        assert list(values) == list(expected)
        assert [type(v) for v in values.values()] == [type(v) for v in expected.values()]


@pytest.mark.unit
def test_stored_lists_reads_only_canonical_list_directories_newest_first(reports_root):  # noqa: F811
    """A directory not named by a canonical UUID, or with neither report nor list file, is not a list."""
    import app.core.list_import_files as list_import_files

    def write(list_id, name=None, report=None, list_name="Canasta", items=()):
        directory = reports_root / (name or list_id)
        directory.mkdir(parents=True)
        if items is not None:
            (directory / list_import_files.LIST_FILE_NAME).write_text(json.dumps(
                {**_envelope(id=list_id, list={"name": list_name}), "items": list(items)}), encoding="utf-8")
        if report is not None:
            (directory / f"import-report_{list_id}_run0001.json").write_text(
                json.dumps({"listId": list_id, **report}), encoding="utf-8")

    ids = [f"0000000{n}-aaaa-4bbb-8ccc-dddddddddddd" for n in range(1, 8)]
    reports_root.mkdir(parents=True)
    (reports_root / "stray-file").write_text("x")
    write(ids[0], report={"listName": "Primera", "projectId": 4, "importedAt": "2026-11-01T00:00:00.000000Z"},
          items=[{"referenceCode": "a", "filenameStem": "a", "title": "A", "sequence": 2},
                 {"referenceCode": "b", "title": 3, "sequence": True}, "x",
                 {"referenceCode": "c", "notes": "n", "action": 1, "assignee": "op", "withdrawn": True,
                  "itemId": "i-1", "retakes": [{"x": 1}], "sequence": 1}])
    write(ids[1], report={"listName": "Segunda", "projectId": 5, "importedAt": "2026-11-02T00:00:00.000000Z",
                          "source": "queue"}, items=None)
    write(ids[2], report=None, list_name="Sin informe", items=[{"referenceCode": "d"}])
    write(ids[3], report=None, items=None)
    write(ids[4], name=ids[4].upper(), report={"listName": "Mayúsculas", "importedAt": "2026-11-03"})
    write(ids[5], name="not-a-uuid", report={"listName": "x"})
    write(ids[6], report={"listName": "Otra lista", "importedAt": "2026-11-01T00:00:00.000000Z"},
          list_name="Otra", items=[])
    (reports_root / ids[6] / list_import_files.LIST_FILE_NAME).write_text(
        json.dumps(_envelope(id=ids[0])), encoding="utf-8")

    got = list_import_files.stored_lists()
    assert got == [
        {"listId": ids[1], "source": "queue", "listName": "Segunda", "projectId": 5,
         "importedAt": "2026-11-02T00:00:00.000000Z", "listFileMissing": True, "doneMarks": {}, "items": []},
        {"listId": ids[6], "source": "file", "listName": "Otra lista", "projectId": None,
         "importedAt": "2026-11-01T00:00:00.000000Z", "listFileMissing": True, "doneMarks": {}, "items": []},
        {"listId": ids[0], "source": "file", "listName": "Primera", "projectId": 4,
         "importedAt": "2026-11-01T00:00:00.000000Z", "listFileMissing": False, "doneMarks": {}, "items": [
             {"position": 4, "sequence": 1, "referenceCode": "c", "filenameStem": None, "title": None,
              "notes": "n", "action": None, "assignee": "op", "withdrawn": True, "itemId": "i-1",
              "retakes": [{"x": 1}]},
             {"position": 1, "sequence": 2, "referenceCode": "a", "filenameStem": "a", "title": "A",
              "notes": None, "action": None, "assignee": None, "withdrawn": False, "itemId": None, "retakes": []},
             {"position": 2, "sequence": None, "referenceCode": "b", "filenameStem": None, "title": None,
              "notes": None, "action": None, "assignee": None, "withdrawn": False, "itemId": None, "retakes": []},
         ]},
        {"listId": ids[2], "source": "file", "listName": "Sin informe", "projectId": None, "importedAt": None,
         "listFileMissing": False, "doneMarks": {}, "items": [
             {"position": 1, "sequence": None, "referenceCode": "d", "filenameStem": None, "title": None,
              "notes": None, "action": None, "assignee": None, "withdrawn": False, "itemId": None,
              "retakes": []}]},
    ]
