"""Find images with identical pixels, whatever their metadata, name or file format."""

import hashlib
from collections import defaultdict
from collections.abc import Callable, Iterable
from pathlib import Path

from PIL import Image, ImageOps, ImageSequence

EIGHT_BIT_MODES = {"1", "L", "LA", "P", "PA", "RGB", "RGBA", "RGBX"}


def _shape(path: Path) -> tuple[int, ...]:
    """Size ignoring rotation, read from the header only."""
    with Image.open(path) as im:
        return tuple(sorted(im.size))


def pixel_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with Image.open(path) as im:
        # Extra MPO pictures are previews; other multi-frame files are pages or animations.
        frames = [im] if im.format == "MPO" else ImageSequence.Iterator(im)
        for frame in frames:
            frame = ImageOps.exif_transpose(frame)
            if frame.mode in EIGHT_BIT_MODES:
                frame = frame.convert("RGBA")
            digest.update(f"{frame.mode}{frame.size}".encode())
            digest.update(frame.tobytes())
    return digest.hexdigest()


def group_duplicates(paths: Iterable[Path], map_fn: Callable = map) -> list[list[Path]]:
    """Group paths by content. Only images sharing their dimensions need decoding."""
    by_shape = defaultdict(list)
    for path in paths:
        by_shape[_shape(path)].append(path)
    groups = [g for g in by_shape.values() if len(g) == 1]
    candidates = [p for g in by_shape.values() if len(g) > 1 for p in g]

    def key(path: Path) -> str:
        try:
            return pixel_hash(path)
        except Exception:  # undecodable: only byte-identical files count as duplicates
            return "raw:" + hashlib.sha256(path.read_bytes()).hexdigest()

    by_hash = defaultdict(list)
    for path, digest in zip(candidates, map_fn(key, candidates)):
        by_hash[digest].append(path)
    return groups + list(by_hash.values())
