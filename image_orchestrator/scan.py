"""Find the photos and videos in a folder and detect anything else."""

import re
import warnings
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from . import video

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
    videos: list[Path] = field(default_factory=list)
    invalid: list[Path] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.images or self.videos) and not self.invalid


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

    def kind(path: Path) -> list[Path]:
        if is_image(path):
            return result.images
        return result.videos if video.probe(path) else result.invalid

    paths = [p for p in folder.iterdir() if p.is_file() and p.name.lower() not in IGNORED_NAMES]
    paths.sort(key=lambda p: natural_key(p.name))
    with ThreadPoolExecutor(4) as pool:
        for path, group in zip(paths, pool.map(kind, paths)):
            group.append(path)
    return result
