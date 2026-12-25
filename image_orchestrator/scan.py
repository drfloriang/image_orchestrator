"""Find the images in a folder and detect anything that is not an image."""

import re
import warnings
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

OLD_RECORD_NAME = ".image_orchestrator.json"  # early versions kept it in the output folder

# Pillow format name -> file extension used in the output folder.
EXTENSIONS = {
    "JPEG": ".jpg",
    "MPO": ".jpg",  # JPEG with embedded extra pictures (iPhone, Nikon); any JPEG viewer reads it
    "PNG": ".png",
    "TIFF": ".tif",
    "WEBP": ".webp",
    "HEIF": ".heic",
    "AVIF": ".avif",
    "BMP": ".bmp",
    "GIF": ".gif",
}
IGNORED_NAMES = {"thumbs.db", "desktop.ini", ".ds_store", OLD_RECORD_NAME}


@dataclass
class ScanResult:
    images: list[Path] = field(default_factory=list)
    invalid: list[Path] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.images) and not self.invalid


def natural_key(name: str) -> list:
    """Sort key that puts image_2 before image_10."""
    return [(0, int(p), "") if p.isdecimal() else (1, 0, p) for p in re.split(r"(\d+)", name.lower())]


def is_image(path: Path) -> bool:
    """Decide by file content; the extension is irrelevant."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with Image.open(path) as im:
                return im.format in EXTENSIONS
    except Exception:  # Pillow plugins raise many types on malformed files
        return False


def scan(folder: Path) -> ScanResult:
    """Check every file directly inside `folder` (subfolders are not searched)."""
    result = ScanResult()
    for path in sorted(folder.iterdir(), key=lambda p: natural_key(p.name)):
        if not path.is_file() or path.name.lower() in IGNORED_NAMES:
            continue
        (result.images if is_image(path) else result.invalid).append(path)
    return result
