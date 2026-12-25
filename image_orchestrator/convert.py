"""Write an image in a target format, keeping resolution, metadata and colour profile."""

import io
import os
import shutil
from pathlib import Path

from PIL import Image, ImageCms, ImageOps

from .scan import EXTENSIONS

TARGETS = {
    "JPEG": {"quality": 95, "subsampling": 0, "optimize": True},
    "PNG": {},
}
# Tags describing how pixels are laid out in a TIFF file: meaningless in any other file.
TIFF_LAYOUT_TAGS = {
    254, 255, 256, 257, 258, 259, 262, 266, 273, 277, 278, 279, 284, 317, 320, 322, 323,
    324, 325, 330, 338, 339, 347, 512, 513, 514, 519, 520, 521, 529, 530, 531, 532, 700, 34675,
}  # fmt: skip
EXIF_IFD, MAKER_NOTE, ORIENTATION = 0x8769, 0x927C, 0x0112
JPEG_SEGMENT_LIMIT = 65_000


def target_extension(target: str) -> str:
    return EXTENSIONS[target.upper()]


def needs_conversion(source_format: str, target: str | None) -> bool:
    return target is not None and EXTENSIONS[source_format] != target_extension(target)


def _exif_bytes(im: Image.Image, target: str) -> bytes:
    exif = im.getexif()
    for tag in (TIFF_LAYOUT_TAGS | {ORIENTATION}) & set(exif):
        del exif[tag]
    data = exif.tobytes() if len(exif) else b""
    if target == "JPEG" and len(data) > JPEG_SEGMENT_LIMIT:
        exif.get_ifd(EXIF_IFD).pop(MAKER_NOTE, None)  # vendor blob, the usual culprit
        data = exif.tobytes()
        if len(data) > JPEG_SEGMENT_LIMIT:
            raise ValueError("metadata too large for JPEG")
    return data


def _prepare(im: Image.Image, target: str) -> tuple[Image.Image, bytes | None]:
    """Return pixels in a mode the target supports, plus the matching colour profile."""
    icc = im.info.get("icc_profile")
    if im.mode == "CMYK":
        if icc:
            im = ImageCms.profileToProfile(
                im, ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile("sRGB"), outputMode="RGB"
            )
        return im.convert("RGB"), None
    if im.mode.startswith("I;16"):
        if target == "PNG":
            return im, icc
        return im.convert("I").point(lambda v: v * (1 / 256)).convert("L"), icc
    if im.mode not in {"1", "L", "LA", "P", "PA", "RGB", "RGBA", "RGBX"}:
        raise ValueError(f"pixel type {im.mode} cannot be stored as {target}")

    transparent = im.has_transparency_data
    if target == "JPEG" and transparent:
        rgba = im.convert("RGBA")
        flat = Image.new("RGB", im.size, "white")
        flat.paste(rgba, mask=rgba.getchannel("A"))
        return flat, icc
    if im.mode == "L":
        return im, icc
    return im.convert("RGBA" if transparent else "RGB"), icc


def convert(source: Path, destination: Path, target: str) -> str:
    """Convert `source`, returning a note for the user (empty if nothing to mention)."""
    with Image.open(source) as im:
        extra_frames = im.format != "MPO" and getattr(im, "n_frames", 1) > 1
        im.seek(0)
        info = dict(im.info)
        # Bake rotation in, as not every format and viewer honours the orientation tag.
        upright = ImageOps.exif_transpose(im)
        exif = _exif_bytes(im, target)
        pixels, icc = _prepare(upright, target)
        options = dict(TARGETS[target])
        if exif:
            options["exif"] = exif
        if icc:
            options["icc_profile"] = icc
        if info.get("dpi"):
            options["dpi"] = info["dpi"]
        xmp = info.get("xmp")
        if target == "JPEG" and isinstance(xmp, bytes) and len(xmp) < JPEG_SEGMENT_LIMIT:
            options["xmp"] = xmp
        # Drop inherited settings (e.g. palette transparency) that no longer match the pixels.
        pixels.info = {}
        pixels.save(destination, target, **options)
    stat = source.stat()
    os.utime(destination, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    return "only the first page/frame was converted" if extra_frames else ""


def copy(source: Path, destination: Path) -> None:
    shutil.copyfile(source, destination)
    stat = source.stat()
    os.utime(destination, ns=(stat.st_atime_ns, stat.st_mtime_ns))
