import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PIL import Image

from image_orchestrator.convert import convert
from image_orchestrator.run import Options, RunError, default_output, run
from image_orchestrator.scan import scan
from image_orchestrator.timestamps import Source, from_filename, read_taken


def picture(seed=0, size=(40, 30), mode="RGB"):
    im = Image.effect_noise(size, 80).convert("RGB")  # random, so every call is unique
    im.putpixel((0, 0), (seed, 0, 0))
    return im.convert(mode)


def save(path, taken=None, offset=None, gps=None, im=None, orientation=None, **kw):
    exif = Image.Exif()
    if taken:
        exif.get_ifd(0x8769)[0x9003] = taken
    if offset:
        exif.get_ifd(0x8769)[0x9011] = offset
    if gps:
        exif.get_ifd(0x8825).update({29: gps[0], 7: gps[1]})
    if orientation:
        exif[0x112] = orientation
    path.parent.mkdir(exist_ok=True)
    (im or picture()).save(path, exif=exif.tobytes(), **kw)
    return path


@pytest.fixture
def folders(tmp_path):
    (tmp_path / "in").mkdir()
    return tmp_path / "in", tmp_path / "out"


def names(folder):
    return sorted(p.name for p in folder.iterdir())


def order(result):
    return [i.source.stem for i in result.added]


# --- Timestamps


def test_order_is_chronological_across_time_zones(folders):
    src, out = folders
    save(src / "tokyo.jpg", "2026:08:01 20:00:00", "+09:00")  # 11:00 UTC
    save(src / "berlin.jpg", "2026:08:01 12:00:00", "+02:00")  # 10:00 UTC
    save(src / "quito.jpg", "2026:08:01 07:00:00", "-05:00")  # 12:00 UTC
    assert order(run(Options(src, out))) == ["berlin", "tokyo", "quito"]
    assert names(out) == ["image_1.jpg", "image_2.jpg", "image_3.jpg"]


def test_gps_time_reveals_the_offset(tmp_path):
    p = save(tmp_path / "a.jpg", "2026:08:29 18:42:56", gps=("2026:08:29", (23.0, 40.0, 1.0)))
    taken = read_taken(p)
    assert taken.source is Source.GPS
    assert taken.when.utcoffset() == timedelta(hours=-5)


def test_windows_zone_is_used_when_the_photo_has_none(tmp_path):
    p = save(tmp_path / "a.jpg", "2026:01:01 12:00:00")
    taken = read_taken(p)
    assert taken.source is Source.EXIF_ASSUMED_ZONE
    assert taken.when == datetime(2026, 1, 1, 12).astimezone()


@pytest.mark.parametrize(
    "name, expected",
    [
        ("20260829_162232310_iOS.jpg", datetime(2026, 8, 29, 16, 22, 32, 310000, timezone.utc)),
        ("PXL_20260829_162232310.jpg", datetime(2026, 8, 29, 16, 22, 32, 310000, timezone.utc)),
        ("IMG_20260829_162232.jpg", datetime(2026, 8, 29, 16, 22, 32).astimezone()),
        ("2026-08-29 16.22.32.png", datetime(2026, 8, 29, 16, 22, 32).astimezone()),
        ("DSCN5291.JPG", None),
        ("20269929_162232.jpg", None),
    ],
)
def test_filename_dates(name, expected):
    assert from_filename(name) == expected


def test_unset_camera_clock_goes_last(folders):
    src, out = folders
    nikon = save(src / "nikon.jpg", "0000:00:00 00:00:00")
    os.utime(nikon, (0, 10**9))  # 2001, older than the dated photo
    save(src / "phone.jpg", "2026:08:01 12:00:00", "+02:00")
    result = run(Options(src, out))
    assert order(result) == ["phone", "nikon"]
    assert not result.added[1].taken.reliable and result.added[1].note


# --- Scan


def test_non_images_are_refused_by_content(folders):
    src, out = folders
    save(src / "ok.jpg")
    (src / "fake.jpg").write_text("not an image")
    (src / "Thumbs.db").write_bytes(b"x")
    (src / "sub").mkdir()
    result = scan(src)
    assert [p.name for p in result.invalid] == ["fake.jpg"] and not result.ok
    with pytest.raises(RunError, match="fake.jpg"):
        run(Options(src, out))
    assert not out.exists()


# --- Deduplication


def test_duplicates_with_other_metadata_and_format(folders):
    src, out = folders
    im = picture()
    save(src / "stripped.png", im=im)
    save(src / "good.png", "2026:08:01 12:00:00", "+02:00", im=im)
    save(src / "lossless.webp", im=im, lossless=True)
    save(src / "other.png", "2026:08:02 12:00:00", "+02:00")
    result = run(Options(src, out))
    assert order(result) == ["good", "other"]
    assert {p.name for p in result.added[0].duplicates} == {"stripped.png", "lossless.webp"}
    assert len(run(Options(src, out.with_name("all"), deduplicate=False)).added) == 4


def test_near_duplicates_and_animations_are_kept(folders):
    src, out = folders
    im = picture()
    save(src / "a.png", im=im)
    changed = im.copy()
    changed.putpixel((5, 5), tuple(255 - v for v in im.getpixel((5, 5))))
    save(src / "b.png", im=changed)
    im.save(src / "c.webp", save_all=True, append_images=[changed], lossless=True)
    assert len(run(Options(src, out)).added) == 3


# --- Conversion


@pytest.mark.parametrize("target, ext, source_ext", [("JPEG", "jpg", "tif"), ("JPEG", "jpg", "png"), ("PNG", "png", "tif"), ("PNG", "png", "webp")]
)
def test_conversion_keeps_size_and_metadata(tmp_path, target, ext, source_ext):
    from PIL import ImageCms

    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    original = picture()
    src = save(
        tmp_path / f"a.{source_ext}", "2026:08:01 12:00:00", "+02:00", ("2026:08:01", (10.0, 0.0, 0.0)),
        im=original, orientation=6, icc_profile=icc, **({"lossless": True} if source_ext == "webp" else {}),
    )  # fmt: skip
    dst = tmp_path / f"out.{ext}"
    convert(src, dst, target)
    with Image.open(dst) as im:
        assert im.size == (30, 40)  # rotation baked in
        assert im.getexif().get(0x112, 1) == 1
        assert im.info["icc_profile"] == icc
        assert im.getexif().get_ifd(0x8769)[0x9011] == "+02:00"
        im.load()
        if target != "JPEG":
            assert im.convert("RGB").tobytes() == original.transpose(Image.Transpose.ROTATE_270).tobytes()
    assert read_taken(dst).source is Source.EXIF_OFFSET
    assert dst.stat().st_mtime_ns == src.stat().st_mtime_ns


def test_transparency_becomes_white_in_jpeg(tmp_path):
    Image.new("RGBA", (16, 16), (255, 0, 0, 0)).save(tmp_path / "a.png")
    convert(tmp_path / "a.png", tmp_path / "a.jpg", "JPEG")
    assert Image.open(tmp_path / "a.jpg").getpixel((8, 8)) == (255, 255, 255)


def test_16_bit_and_cmyk(tmp_path):
    Image.new("I;16", (16, 16), 32768).save(tmp_path / "g.png")
    convert(tmp_path / "g.png", tmp_path / "g.jpg", "JPEG")
    assert abs(Image.open(tmp_path / "g.jpg").getpixel((8, 8)) - 128) <= 1
    Image.new("I;16", (16, 16), 32768).save(tmp_path / "g.tif")
    convert(tmp_path / "g.tif", tmp_path / "g2.png", "PNG")
    assert Image.open(tmp_path / "g2.png").getpixel((8, 8)) == 32768
    Image.new("CMYK", (16, 16), (0, 0, 0, 0)).save(tmp_path / "c.tif")
    convert(tmp_path / "c.tif", tmp_path / "c.png", "PNG")
    assert Image.open(tmp_path / "c.png").getpixel((8, 8)) == (255, 255, 255)


def test_target_format_is_copied_unchanged_and_mixed_formats_stay_without_target(folders):
    src, out = folders
    a = save(src / "a.JPEG", "2026:08:01 12:00:00", "+02:00")
    save(src / "b.png", "2026:08:02 12:00:00", "+02:00")
    run(Options(src, out))
    assert names(out) == ["image_1.jpg", "image_2.jpg"]
    assert (out / "image_1.jpg").read_bytes() == a.read_bytes()
    mixed = out.with_name("mixed")
    run(Options(src, mixed, target=None))
    assert names(mixed) == ["image_1.jpg", "image_2.png"]


def test_unconvertible_image_is_copied_not_lost(folders):
    src, out = folders
    broken = save(src / "a.png", im=picture(size=(300, 300)))
    broken.write_bytes(broken.read_bytes()[:20000])
    assert run(Options(src, out)).added[0].failed and names(out) == ["image_1.png"]


# --- Repeated runs: whatever is in the output folder stays exactly as it is


def contents(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def test_new_images_are_added_after_existing_ones(folders):
    src, out = folders
    save(src / "b.png", "2026:08:02 12:00:00", "+02:00")
    save(src / "c.jpg", "2026:08:03 12:00:00", "+02:00")
    run(Options(src, out))
    before = contents(out)
    save(src / "e.jpg", "2026:08:05 12:00:00", "+02:00")
    save(src / "a.jpg", "2026:08:01 12:00:00", "+02:00")
    result = run(Options(src, out))
    assert [(i.source.name, i.output) for i in result.added] == [("a.jpg", "image_3.jpg"), ("e.jpg", "image_4.jpg")]
    assert [(p.name, n) for p, n in result.skipped] == [("b.png", "image_1.jpg"), ("c.jpg", "image_2.jpg")]
    assert contents(out).items() > before.items()


@pytest.mark.parametrize("deduplicate", [True, False])
def test_deleted_originals_keep_their_sorted_copies(folders, deduplicate):
    src, out = folders
    for name in ("beach.png", "sunset.jpg"):
        save(src / name)
    run(Options(src, out, deduplicate=deduplicate))
    before = contents(out)
    for path in src.iterdir():
        path.unlink()
    save(src / "birthday.jpg")
    run(Options(src, out, deduplicate=deduplicate))
    assert names(out) == ["image_1.jpg", "image_2.jpg", "image_3.jpg"]
    assert contents(out).items() > before.items()


@pytest.mark.parametrize("deduplicate", [True, False])
@pytest.mark.parametrize("lose_record", [True, False])
def test_running_again_adds_nothing(folders, state_dir, deduplicate, lose_record):
    src, out = folders
    im = picture()
    save(src / "a.png", im=im)
    save(src / "a_copy.png", im=im)
    save(src / "b.jpg")
    options = Options(src, out, deduplicate=deduplicate)
    run(options)
    before = contents(out)
    assert len(before) == (2 if deduplicate else 3)
    if lose_record:
        shutil.rmtree(state_dir)
    for _ in range(2):
        result = run(options)
        assert not result.added and len(result.skipped) == 3
        assert contents(out) == before


def test_other_format_does_not_add_images_again(folders):
    src, out = folders
    save(src / "a.webp", quality=50)
    run(Options(src, out))
    assert not run(Options(src, out, target="PNG")).added


def test_duplicate_of_an_existing_image_is_not_added(folders):
    src, out = folders
    im = picture()
    save(src / "a.png", im=im)
    run(Options(src, out))
    save(src / "other_metadata.png", "2026:08:01 12:00:00", "+02:00", im=im)
    assert not run(Options(src, out)).added


def test_foreign_edited_and_deleted_files(folders):
    src, out = folders
    save(src / "a.jpg", "2026:08:01 12:00:00", "+02:00")
    save(src / "b.jpg", "2026:08:02 12:00:00", "+02:00")
    out.mkdir()
    (out / "notes.txt").write_text("mine")
    (out / "IMAGE_7.txt").write_text("mine")
    run(Options(src, out))
    assert names(out) == ["IMAGE_7.txt", "image_8.jpg", "image_9.jpg", "notes.txt"]
    save(out / "image_8.jpg")  # edited by the user: kept, and the original is added again
    (out / "image_9.jpg").unlink()
    before = contents(out)
    assert order(run(Options(src, out))) == ["a", "b"]
    assert contents(out).items() > before.items()


def test_record_of_early_versions_is_removed(folders):
    src, out = folders
    save(src / "a.jpg")
    out.mkdir()
    (out / ".image_orchestrator.json").write_text("{}")
    run(Options(src, out))
    assert names(out) == ["image_1.jpg"]


def test_bad_options(folders):
    src, out = folders
    save(src / "a.jpg")
    with pytest.raises(RunError, match="different"):
        run(Options(src, src))
    network = Path(f"//localhost/{src.drive[0]}$", *src.parts[1:])
    if network.is_dir():  # needs administrative shares
        with pytest.raises(RunError, match="different"):
            run(Options(src, network))
    with pytest.raises(RunError, match="prefix"):
        run(Options(src, out, prefix="../x"))
    assert default_output(src).name == "in_sorted"
