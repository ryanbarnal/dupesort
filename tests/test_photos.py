"""Photos: every common format (PNG, GIF, AVIF, Apple HEIC, camera RAW…) is scanned and
matched, also across formats."""

import io
import sys
import types

from PIL import Image, ImageDraw

from dupesort import photos
from dupesort.core.scanner import scan
from dupesort.settings import Settings


def picture(seed=0, size=(640, 480)):
    img = Image.new("RGB", size, (30, 60, 90) if not seed else (200, 180, 40))
    d = ImageDraw.Draw(img)
    for i in range(12):
        x = (i * 53 + seed * 97) % size[0]
        d.ellipse([x, (i * 37) % size[1], x + 120, (i * 37) % size[1] + 90],
                  fill=((i * 40) % 255, (i * 90 + seed * 60) % 255, (i * 20) % 255))
    return img


def test_formats_are_scanned_and_matched_across_formats(tmp_path):
    pic = picture()
    pic.save(tmp_path / "beach.png")
    pic.resize((320, 240)).save(tmp_path / "beach small.avif")
    pic.save(tmp_path / "beach.jfif", "JPEG", quality=85)
    picture(1).save(tmp_path / "forest.gif")
    pic.resize((64, 48)).save(tmp_path / "icon.ico")
    (tmp_path / "IMG_0001.CR3").write_bytes(b"raw")  # found even without a RAW reader
    names = {f.path.name for f in scan([tmp_path], "photos")}
    assert names == {"beach.png", "beach small.avif", "beach.jfif", "forest.gif", "icon.ico",
                     "IMG_0001.CR3"}
    groups = photos.find_duplicates([f for f in scan([tmp_path], "photos")
                                     if f.path.suffix != ".CR3"], Settings())
    [g] = [g for g in groups if "beach.png" in {f.path.name for f in g.files}]
    assert {f.path.name for f in g.files} >= {"beach.png", "beach small.avif", "beach.jfif"}
    assert "forest.gif" not in {f.path.name for f in g.files}


def test_camera_raw_files(tmp_path, monkeypatch):
    """A RAW file is read through LibRaw (rawpy): its built-in preview is compared, its real
    size is used, and it's the copy kept over a JPEG of the same shot."""
    buf = io.BytesIO()
    picture().resize((320, 240)).save(buf, "JPEG")  # the preview a camera stores in the RAW

    class Raw:
        sizes = types.SimpleNamespace(width=6000, height=4000)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_thumb(self):
            return types.SimpleNamespace(format="jpeg", data=buf.getvalue())

    fake = types.SimpleNamespace(imread=lambda path: Raw(),
                                 ThumbFormat=types.SimpleNamespace(JPEG="jpeg"))
    monkeypatch.setitem(sys.modules, "rawpy", fake)

    (tmp_path / "IMG_0001.NEF").write_bytes(b"pretend raw " * 100)
    picture().save(tmp_path / "IMG_0001.JPG", "JPEG", quality=90)
    files = scan([tmp_path], "photos")
    groups = photos.find_duplicates(files, Settings())
    from dupesort.core.duplicates import choose_keepers

    choose_keepers(groups, "best", photos.quality)
    [g] = groups
    raw = next(f for f in g.files if f.path.suffix == ".NEF")
    assert raw.info["width"] == 6000 and raw.info["raw"]
    assert [g.files[i].path.name for i in g.keep] == ["IMG_0001.NEF"]
    assert photos.thumbnail(raw.path).size[0] <= 320


def test_raw_without_a_reader_is_still_matched_when_identical(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "rawpy", None)  # rawpy not installed
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "IMG_2.DNG").write_bytes(b"same raw bytes" * 50)
    (tmp_path / "IMG_2.DNG").write_bytes(b"same raw bytes" * 50)
    groups = photos.find_duplicates(scan([tmp_path], "photos"), Settings())
    assert [len(g.files) for g in groups] == [2] and groups[0].reason == "Identical file"
