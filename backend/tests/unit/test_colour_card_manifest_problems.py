"""The key and identity problems colour_card_manifest.manifest_problems finds in a volume's calibration entries."""
from app.core.colour_card_manifest import manifest_problems

STEM = "s"


def _shot(name="s-cc_1_c0.jpg", **extra):
    entry = {"filename": name, "objectKey": f"{STEM}/calibration/{name}", "captureId": f"id-{name}"}
    entry.update(extra)
    return entry


def test_well_formed_entries_have_no_problems():
    shot = _shot(previewObjectKey=f"{STEM}/calibration/s-cc_1_c0_preview.jpg")
    assert manifest_problems(STEM, [shot], []) == ([], [])


def test_a_bad_name_is_the_only_key_problem_of_its_shot():
    shots = [_shot(name="a/b", objectKey="wrong"), _shot(name=None)]
    keys, identity = manifest_problems(STEM, shots, [])
    assert keys == ["'a/b' holds / or \\", "None empty, . or .."]
    assert identity == []


def test_a_preview_name_too_long_is_a_key_problem():
    name = "x" * 190 + ".jpg"
    preview = "x" * 190 + "_preview.jpg"
    keys, _ = manifest_problems(STEM, [_shot(name=name)], [])
    assert keys == [f"{preview!r} is 202 bytes long"]


def test_keys_outside_the_calibration_folder_are_key_problems():
    shot = _shot(objectKey="other/key", previewObjectKey="other/preview")
    keys, _ = manifest_problems(STEM, [shot], [])
    assert keys == [
        "other/key is not s/calibration/s-cc_1_c0.jpg",
        "other/preview is not s/calibration/s-cc_1_c0_preview.jpg",
    ]


def test_a_shot_sharing_a_page_or_another_shots_id_or_key_is_an_identity_problem():
    page = {"captureId": "p1", "objectKey": "s/pages/p1.jpg", "previewObjectKey": "", "other": "x"}
    first = _shot(name="a.jpg", captureId="p1")
    second = _shot(name="b.jpg", captureId="id-a", objectKey="s/pages/p1.jpg")
    third = _shot(name="c.jpg", captureId="id-a", previewObjectKey=None)
    keys, identity = manifest_problems(STEM, [first, second, third], [page])
    assert keys == ["s/pages/p1.jpg is not s/calibration/b.jpg", "None is not s/calibration/c_preview.jpg"]
    assert identity == [
        "captureId p1 is also a page's",
        "objectKey s/pages/p1.jpg is also a page's",
        "captureId id-a is also another shot's",
    ]


def test_a_capture_id_equal_to_an_object_key_is_not_shared():
    page = {"objectKey": "same"}
    shot = _shot(name="a.jpg", captureId="same")
    assert manifest_problems(STEM, [shot], [page]) == ([], [])
