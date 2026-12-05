"""The reduced preview of an image (1,600 px): how it is made, where it is kept, and that a free keeps it.

Images are small synthetic JPEGs, a little larger than 1,600 px on their
longer side, so a real resize takes place. Freeing uses the local directory
remote of tests/unit/test_image_upload.py.

    python -m pytest tests/unit/test_reduced_preview.py

Version: 0.5.0
"""

import io
from pathlib import Path

import pytest

from tests.unit.test_image_upload import STEM, _image, _run, _volume, remote  # noqa: F401
from tests.unit.test_offsite_free import _as, _free, _image_row, _set_status  # noqa: F401


def jpeg(width=2000, height=1500, orientation=None) -> bytes:
    from PIL import Image

    img = Image.new("RGB", (width, height), (180, 160, 120))
    for x in range(0, width, 50):  # some detail, so the encoder has something to keep
        img.paste((40, 40, 40), (x, 0, x + 5, height))
    out = io.BytesIO()
    if orientation is None:
        img.save(out, "JPEG", quality=90)
    else:
        exif = Image.Exif()
        exif[0x0112] = orientation
        img.save(out, "JPEG", quality=90, exif=exif.tobytes())
    return out.getvalue()


def _size(path: Path):
    from PIL import Image

    with Image.open(path) as img:
        return img.format, img.size


def _reduced(root: Path, image_id: int) -> Path:
    return root / STEM / "thumbnails" / f"img{image_id}_1600.jpg"


# ---------------------------------------------------------------------------
# Making it
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_jpeg_master_gets_a_1600_px_jpeg_upright_in_the_volumes_thumbnails(db_session, override_projects_root):
    from app.core import reduced_preview

    vol = _volume(db_session)
    # EXIF orientation 6: the stored pixels are 2000 x 1500, the page is shown 1500 x 2000.
    img = _image(db_session, vol, override_projects_root, "f1.jpg", jpeg(2000, 1500, orientation=6))

    made = reduced_preview.ensure(img.id, img.file_path)

    assert made == _reduced(override_projects_root, img.id).resolve()
    assert _size(made) == ("JPEG", (1200, 1600))
    assert [p.name for p in made.parent.iterdir() if p.name.endswith(".part")] == []


@pytest.mark.unit
def test_a_raw_master_gets_it_from_its_preview_and_never_from_the_raw(db_session, override_projects_root):
    from app.core import reduced_preview

    vol = _volume(db_session)
    img = _image(db_session, vol, override_projects_root, "f1.CR2", b"not a picture Pillow reads",
                 preview=jpeg(1800, 2400))

    made = reduced_preview.ensure(img.id, img.file_path)

    assert _size(made) == ("JPEG", (1200, 1600))


@pytest.mark.unit
def test_none_without_a_source_on_the_card_or_outside_the_stem_layout(db_session, override_projects_root):
    from app.core import reduced_preview

    vol = _volume(db_session)
    raw = _image(db_session, vol, override_projects_root, "f1.CR2", b"raw only")
    old_vol = _volume(db_session, name="Tomo viejo", stem=None)
    old = _image(db_session, old_vol, override_projects_root, "f2.jpg", jpeg())

    assert reduced_preview.ensure(raw.id, raw.file_path) is None
    assert reduced_preview.ensure(old.id, old.file_path) is None
    assert not _reduced(override_projects_root, raw.id).exists()
    assert list((override_projects_root / "p").rglob("*_1600.jpg")) == []


@pytest.mark.unit
def test_a_file_pillow_cannot_read_gives_none_and_leaves_nothing(db_session, override_projects_root):
    from app.core import reduced_preview

    vol = _volume(db_session)
    img = _image(db_session, vol, override_projects_root, "f1.jpg", b"jpeg in name only")

    assert reduced_preview.ensure(img.id, img.file_path) is None
    assert [p.name for p in (override_projects_root / STEM / "thumbnails").iterdir()] == ["f1_thumb.jpg"]


@pytest.mark.unit
def test_the_worker_makes_it_after_the_upload_is_committed(client, db_session, override_projects_root, monkeypatch):
    from app.core import reduced_preview
    from app.models.record import Record

    monkeypatch.setattr(reduced_preview.worker, "enabled", True)
    _as("admin")
    vol = _volume(db_session)
    rec = Record(title="r", collection_id=vol.id, capture_mode="single")
    db_session.add(rec)
    db_session.commit()

    response = client.post(f"/records/{rec.id}/images", files={"file": ("p.jpg", jpeg(), "image/jpeg")})

    assert response.status_code == 200, response.text
    assert reduced_preview.worker.drain(timeout=30)
    assert _size(_reduced(override_projects_root, response.json()["id"])) == ("JPEG", (1600, 1200))


@pytest.mark.unit
def test_the_capture_routes_hand_each_committed_image_to_the_worker(backend_root):
    """Both capture routes submit their images after the commit, never before it."""
    text = (backend_root / "app" / "api" / "cameras.py").read_text()
    for kind, call in (("single", "reduced_preview.submit([(img.id, img.file_path)])"),
                       ("dual", "reduced_preview.submit([(img0.id, img0.file_path), (img1.id, img1.file_path)])")):
        commit = text.index(f'stored = _commit_capture(db, request, "{kind}", current_user)')
        assert text.index(call) > commit


# ---------------------------------------------------------------------------
# Serving it
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_route_makes_it_on_demand_and_keeps_serving_it_once_the_master_is_gone(
        client, db_session, override_projects_root):
    _as("reviewer")
    vol = _volume(db_session)
    img = _image(db_session, vol, override_projects_root, "f1.jpg", jpeg())

    first = client.get(f"/records/images/{img.id}/reduced")
    assert first.status_code == 200, first.text
    assert first.headers["content-type"] == "image/jpeg"
    assert first.headers["content-disposition"].startswith("inline")

    (override_projects_root / STEM / "captures" / "f1.jpg").unlink()
    second = client.get(f"/records/images/{img.id}/reduced")
    assert second.status_code == 200 and second.content == first.content


@pytest.mark.unit
def test_the_route_answers_404_when_there_is_none(client, db_session, override_projects_root):
    _as("operator")
    vol = _volume(db_session)
    img = _image(db_session, vol, override_projects_root, "f1.CR2", b"raw only")

    assert client.get(f"/records/images/{img.id}/reduced").status_code == 404
    assert client.get("/records/images/999999/reduced").status_code == 404


def _restore_drops(db, img):
    """What a database restore from an earlier dump does to the image: its row is gone, its files are not."""
    from sqlalchemy import text

    image_id = img.id
    db.execute(text("DELETE FROM record_images WHERE id = :i"), {"i": image_id})
    db.commit()
    db.expunge(img)
    return image_id


def _earlier_images_reduced_preview(db, root):
    """An image with its reduced preview made, dropped by a restore; another image of the volume then takes its id."""
    import os
    import time

    from app.core import reduced_preview

    vol = _volume(db)
    earlier = _image(db, vol, root, "f1.jpg", jpeg(2000, 1500))
    made = reduced_preview.ensure(earlier.id, earlier.file_path)
    assert _size(made) == ("JPEG", (1600, 1200))
    old = time.time() - 3600
    for path in (Path(earlier.file_path), made):
        os.utime(path, (old, old))
    image_id = _restore_drops(db, earlier)
    later = _image(db, vol, root, "f2.jpg", jpeg(1500, 2000))
    assert later.id == image_id
    return vol, later, made


@pytest.mark.unit
def test_an_earlier_images_reduced_preview_is_not_shown_for_a_later_image_with_its_id(
        client, db_session, override_projects_root):
    vol, later, path = _earlier_images_reduced_preview(db_session, override_projects_root)
    _as("reviewer")

    response = client.get(f"/records/images/{later.id}/reduced")

    assert response.status_code == 200
    from PIL import Image
    with Image.open(io.BytesIO(response.content)) as shown:
        assert shown.size == (1200, 1600)
    assert _size(path) == ("JPEG", (1200, 1600))


@pytest.mark.unit
def test_freeing_makes_again_an_earlier_images_reduced_preview_left_under_the_id(
        remote, db_session, override_projects_root):
    vol, later, path = _earlier_images_reduced_preview(db_session, override_projects_root)
    from app.models.record import Record

    assert _run(db_session)["uploaded"] == 1
    for record in db_session.query(Record).filter(Record.collection_id == vol.id):
        record.status = "in_review"
    db_session.commit()

    result = _free(db_session, vol)

    assert result["refused"] == [], result
    assert result["reduced_previews"] == {"made": 1, "failed": []}
    assert _size(path) == ("JPEG", (1200, 1600))


# ---------------------------------------------------------------------------
# Freeing keeps it
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_freeing_makes_it_first_keeps_it_and_does_not_count_it(remote, db_session, override_projects_root):
    vol = _volume(db_session)
    data = jpeg()
    img = _image(db_session, vol, override_projects_root, "f2.jpg", data)
    assert _run(db_session)["uploaded"] == 1
    _set_status(db_session, img, "in_review")
    reduced = _reduced(override_projects_root, img.id)
    assert not reduced.exists()

    result = _free(db_session, vol)

    assert result["refused"] == [], result
    assert result["freed"] == {"files": 1, "bytes": len(data)}
    assert result["reduced_previews"] == {"made": 1, "failed": []}
    assert not (override_projects_root / STEM / "captures" / "f2.jpg").exists()
    assert _size(reduced) == ("JPEG", (1600, 1200))
    assert _image_row(db_session, img.id).master_freed_at is not None


@pytest.mark.unit
def test_an_image_without_a_reduced_preview_is_freed_all_the_same(remote, db_session, override_projects_root):
    vol = _volume(db_session)
    img = _image(db_session, vol, override_projects_root, "f2.jpg", b"jpeg two")
    assert _run(db_session)["uploaded"] == 1
    _set_status(db_session, img, "in_review")

    result = _free(db_session, vol)

    assert result["freed"]["files"] == 1
    assert result["reduced_previews"] == {"made": 0, "failed": [img.id]}


# ---------------------------------------------------------------------------
# Other readers of the volume's folder
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_deleting_the_image_removes_it(client, db_session, override_projects_root):
    from app.core import reduced_preview

    _as("admin")
    vol = _volume(db_session)
    img = _image(db_session, vol, override_projects_root, "f1.jpg", jpeg())
    made = reduced_preview.ensure(img.id, img.file_path)
    assert made.exists()

    response = client.delete(f"/records/images/{img.id}")

    assert response.status_code == 200, response.text
    assert not made.exists()


@pytest.mark.unit
def test_the_layout_migration_owns_a_rows_reduced_preview_and_reads_an_orphan_as_regenerable(
        db_session, override_projects_root):
    from app.core import reduced_preview
    from app.core.volume_layout import _foreign_entries

    vol = _volume(db_session)
    img = _image(db_session, vol, override_projects_root, "f1.jpg", jpeg())
    reduced_preview.ensure(img.id, img.file_path)
    orphan = override_projects_root / STEM / "thumbnails" / "img999999_1600.jpg"
    orphan.write_bytes(b"x")
    staging = override_projects_root / STEM / "thumbnails" / f".img{img.id}_1600.jpg.0123abcd.part"
    staging.write_bytes(b"x")
    temps, orphans = [], []

    foreign = _foreign_entries(db_session, override_projects_root / STEM, vol.id, temps, orphans)

    assert foreign == []
    assert orphans == [str(orphan.resolve())]
    assert temps == [str(staging.resolve())]


@pytest.mark.unit
def test_the_integrity_scan_does_not_read_it_as_an_unknown_image(db_session, override_projects_root):
    from app.core import reduced_preview
    from app.core.integrity import _iter_image_files

    vol = _volume(db_session)
    img = _image(db_session, vol, override_projects_root, "f1.jpg", jpeg())
    made = reduced_preview.ensure(img.id, img.file_path)

    assert made not in set(_iter_image_files(override_projects_root.resolve()))


@pytest.mark.unit
def test_removing_a_testing_volumes_images_names_their_reduced_previews(db_session, override_projects_root):
    from app.core.testing_space import _row_files

    master = override_projects_root / STEM / "captures" / "f1.jpg"
    files = _row_files(db_session, [(str(master), None, 7)], [str(master)])

    assert override_projects_root / STEM / "thumbnails" / "img7_1600.jpg" in files
    assert master in files
