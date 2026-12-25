"""Plan and execute one complete run: sort, deduplicate, convert, add to the output folder.

Files already in the output folder are never changed, replaced or deleted.
"""

import filecmp
import hashlib
import json
import os
import re
import shutil
import tempfile
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from . import convert as conv
from .dedupe import group_duplicates
from .scan import EXTENSIONS, OLD_RECORD_NAME, natural_key, scan
from .timestamps import Taken, read_taken

STATE_DIR = Path(tempfile.gettempdir()) / "ImageOrchestrator"
STAGING_NAME = ".image_orchestrator_tmp"
WORKERS = min(4, os.cpu_count() or 1)  # full-size photos need ~100 MB each while converting

Progress = Callable[[int, int, str], None]


class RunError(Exception):
    """A problem the user can fix; the message is shown as is."""


@dataclass
class Options:
    input_dir: Path
    output_dir: Path
    prefix: str = "image_"
    deduplicate: bool = True
    target: str | None = "JPEG"  # None keeps every image in its own format


@dataclass
class Item:
    source: Path
    taken: Taken
    format: str
    checksum: str
    duplicates: list[Path] = field(default_factory=list)
    staged: Path | None = None
    output: str = ""
    note: str = ""
    failed: bool = False  # could not be converted, original copied instead


@dataclass
class Result:
    added: list[Item] = field(default_factory=list)
    skipped: list[tuple[Path, str]] = field(default_factory=list)  # input, its image in the output


def default_output(input_dir: Path) -> Path:
    return input_dir.with_name(input_dir.name + "_sorted")


def check_options(options: Options) -> None:
    source, output = options.input_dir, options.output_dir
    if not source.is_dir():
        raise RunError("The input folder does not exist.")
    # samefile compares the folders on disk, so network paths and links cannot disguise them.
    if source.resolve() == output.resolve() or (output.exists() and os.path.samefile(source, output)):
        raise RunError("The output folder must be different from the input folder.")
    if output.exists() and not output.is_dir():
        raise RunError("The output path is a file, not a folder.")
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', options.prefix):
        raise RunError('The name prefix must not contain any of < > : " / \\ | ? *')


# --- Record: which input became which output file ---------------------------------------------
# It lives in the system's temp directory, so the output folder contains nothing but images. It
# only saves work: without it, images already in the output are recognized by their content.


def _signature(path: Path) -> list[int]:
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns]


def record_path(folder: Path) -> Path:
    key = os.path.normcase(folder.resolve())
    return STATE_DIR / f"{hashlib.sha256(key.encode()).hexdigest()[:16]}.json"


def _read_record(folder: Path) -> dict[str, list]:
    """Output name -> [size, modified, checksum of the input], for files unchanged since."""
    try:
        files = json.loads(record_path(folder).read_text("utf-8"))["files"]
        return {
            name: entry
            for name, entry in files.items()
            if len(entry) == 3 and (folder / name).is_file() and _signature(folder / name) == entry[:2]
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _write_record(folder: Path, files: dict[str, list]) -> None:
    path = record_path(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".new")
    temporary.write_text(json.dumps({"folder": str(folder), "files": files}, indent=1), "utf-8")
    os.replace(temporary, path)


# --- Planning ---------------------------------------------------------------------------------


def _describe(path: Path) -> Item:
    with Image.open(path) as im:
        image_format = im.format
    with path.open("rb") as file:
        checksum = hashlib.file_digest(file, "sha256").hexdigest()
    return Item(path, read_taken(path), image_format, checksum)


def _sort_key(item: Item):
    return (not item.taken.reliable, item.taken.when, natural_key(item.source.name))


def _match_recorded(items: list[Item], record: dict[str, list]) -> dict[Path, str]:
    """Inputs that an earlier run already added. Each output file accounts for one input."""
    outputs = defaultdict(list)
    for name, (*_, checksum) in record.items():
        outputs[checksum].append(name)
    return {i.source: outputs[i.checksum].pop() for i in items if outputs[i.checksum]}


def plan(
    images: list[Path], existing: list[Path], record: dict[str, list], options: Options, pool: ThreadPoolExecutor
) -> Result:
    """Decide which images have to be added, in chronological order."""
    items = {i.source: i for i in pool.map(_describe, images)}
    present = _match_recorded(list(items.values()), record)
    result = Result()
    if options.deduplicate:
        present |= {p: p.name for p in existing}
        groups = group_duplicates([*images, *existing], pool.map)
    else:
        groups = [[p] for p in images]

    for group in groups:
        inputs = [p for p in group if p in items]
        if already := next((present[p] for p in group if p in present), None):
            result.skipped += [(p, already) for p in inputs]
            continue
        # Keep the copy that knows best when it was taken, then the largest file.
        best, *rest = sorted(
            inputs, key=lambda p: (items[p].taken.source, -p.stat().st_size, natural_key(p.name))
        )
        items[best].duplicates = rest
        result.added.append(items[best])
    result.added.sort(key=_sort_key)
    return result


# --- Execution --------------------------------------------------------------------------------


def _stage(item: Item, path: Path, target: str | None) -> None:
    """Write the finished image to `path` (given without extension) in the staging folder."""
    original = path.with_suffix(EXTENSIONS[item.format])
    item.staged = original
    if conv.needs_conversion(item.format, target):
        item.staged = path.with_suffix(conv.target_extension(target))
        try:
            item.note = conv.convert(item.source, item.staged, target)
            return
        except Exception as error:
            if isinstance(error, OSError) and error.errno is not None:
                raise  # disk full, access denied...: a real I/O problem
            # Never lose a photo because it cannot be converted.
            item.staged.unlink(missing_ok=True)
            item.staged = original
            item.failed = True
            item.note = f"could not be converted ({error}), original copied"
    conv.copy(item.source, original)


def _skip_identical(result: Result, existing: list[Path], record: dict[str, list]) -> None:
    """Skip images whose finished file is already there, for when the record was lost."""
    by_size = defaultdict(list)
    for path in existing:
        if path.name not in record:
            by_size[path.stat().st_size].append(path)
    remaining = []
    for item in result.added:
        candidates = by_size[item.staged.stat().st_size]
        match = next((p for p in candidates if filecmp.cmp(p, item.staged, shallow=False)), None)
        if match is None:
            remaining.append(item)
            continue
        candidates.remove(match)
        record[match.name] = [*_signature(match), item.checksum]
        result.skipped += [(p, match.name) for p in (item.source, *item.duplicates)]
    result.added = remaining


def _next_number(folder: Path, prefix: str) -> int:
    pattern = re.compile(re.escape(prefix) + r"(\d+)(\..*)?", re.IGNORECASE)
    matches = (pattern.fullmatch(p.name) for p in folder.iterdir())
    return max((int(m[1]) for m in matches if m), default=0) + 1


def _publish(items: list[Item], folder: Path, prefix: str, record: dict[str, list]) -> None:
    for number, item in enumerate(items, _next_number(folder, prefix)):
        item.output = f"{prefix}{number}{item.staged.suffix}"
        if (folder / item.output).exists():
            raise RunError(f"{item.output} appeared in the output folder during the run. Please run again.")
        os.rename(item.staged, folder / item.output)  # on Windows this never overwrites
        record[item.output] = [*_signature(folder / item.output), item.checksum]
        if not item.taken.reliable:
            item.note = "; ".join(filter(None, ["no capture date, placed at the end", item.note]))


def run(options: Options, progress: Progress = lambda done, total, text: None) -> Result:
    """Do everything. New images only appear in the output folder once all of them are ready."""
    check_options(options)
    found = scan(options.input_dir)
    if found.invalid:
        raise RunError("Not an image: " + ", ".join(p.name for p in found.invalid))
    if not found.images:
        raise RunError("The input folder contains no images.")

    output = options.output_dir
    output.mkdir(parents=True, exist_ok=True)
    staging = output / STAGING_NAME
    with ThreadPoolExecutor(WORKERS) as pool:
        progress(0, len(found.images), "Reading dates and comparing images ...")
        existing = scan(output).images
        record = _read_record(output)
        result = plan(found.images, existing, record, options, pool)

        if staging.exists():  # left over from an interrupted run
            shutil.rmtree(staging)
        staging.mkdir()
        try:
            total = len(result.added)
            jobs = pool.map(
                lambda job: _stage(job[1], staging / str(job[0]), options.target), enumerate(result.added)
            )
            for done, _ in enumerate(jobs, 1):
                progress(done, total, f"Preparing image {done} of {total} ...")
            _skip_identical(result, existing, record)
            _publish(result.added, output, options.prefix, record)
            _write_record(output, record)
            (output / OLD_RECORD_NAME).unlink(missing_ok=True)
        except BaseException:
            pool.shutdown(cancel_futures=True)
            raise
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    result.skipped.sort(key=lambda s: natural_key(s[0].name))
    progress(1, 1, "")
    return result
