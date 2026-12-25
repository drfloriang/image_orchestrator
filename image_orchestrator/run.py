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
import threading
from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from . import convert as conv
from . import video
from .dedupe import group_duplicates, group_videos
from .scan import EXTENSIONS, OLD_RECORD_NAME, ScanResult, natural_key, scan
from .timestamps import Taken, read_taken, read_video_taken

STATE_DIR = Path(tempfile.gettempdir()) / "ImageOrchestrator"
STAGING_NAME = ".image_orchestrator_tmp"
WORKERS = min(4, os.cpu_count() or 1)  # full-size photos need ~100 MB each while converting

Progress = Callable[[float, int, str], None]


class RunError(Exception):
    """A problem the user can fix; the message is shown as is."""


@dataclass
class Options:
    input_dir: Path
    output_dir: Path
    prefix: str = "image_"
    deduplicate: bool = True
    target: str | None = "JPEG"  # None keeps every image in its own format
    video_target: str | None = "MP4"  # the same for videos


@dataclass
class Item:
    source: Path
    taken: Taken
    extension: str  # of an unchanged copy
    checksum: str
    video: video.Video | None = None  # None for images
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
# It lives in the system's temp directory, so the output folder contains only photos and videos.
# It only saves work: without it, files already in the output are recognized by their content.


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


def _describe(path: Path, is_video: bool) -> Item:
    video.check_stopped()
    with path.open("rb") as file:
        checksum = hashlib.file_digest(file, "sha256").hexdigest()
    if is_video:
        info = video.probe(path)
        return Item(path, read_video_taken(path, info), info.extension, checksum, info)
    with Image.open(path) as im:
        extension = EXTENSIONS[im.format]
    return Item(path, read_taken(path), extension, checksum)


def _sort_key(item: Item):
    return (not item.taken.reliable, item.taken.when, natural_key(item.source.name))


def _match_recorded(items: list[Item], record: dict[str, list]) -> dict[Path, str]:
    """Inputs that an earlier run already added. Each output file accounts for one input."""
    outputs = defaultdict(list)
    for name, (*_, checksum) in record.items():
        outputs[checksum].append(name)
    return {i.source: outputs[i.checksum].pop() for i in items if outputs[i.checksum]}


def plan(
    found: ScanResult, existing: ScanResult, record: dict[str, list], options: Options, pool: ThreadPoolExecutor
) -> Result:
    """Decide which photos and videos have to be added, in one chronological order."""
    inputs = [*((p, False) for p in found.images), *((p, True) for p in found.videos)]
    items = {i.source: i for i in pool.map(lambda job: _describe(*job), inputs)}
    present = _match_recorded(list(items.values()), record)
    result = Result()
    if options.deduplicate:
        present |= {p: p.name for p in [*existing.images, *existing.videos]}
        groups = group_duplicates([*found.images, *existing.images], pool.map)
        groups += group_videos([*found.videos, *existing.videos], pool.map)
    else:
        groups = [[p] for p in items]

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


def _stage(item: Item, path: Path, options: Options, progress: Callable[[float], None]) -> None:
    """Write the finished file to `path` (given without extension) in the staging folder."""
    video.check_stopped()
    if item.video:
        target = options.video_target
        extension = video.TARGETS[target] if target else item.extension
    else:
        target = options.target
        extension = conv.target_extension(target) if target else item.extension
    original = path.with_suffix(item.extension)
    item.staged = original
    if extension != item.extension:
        item.staged = path.with_suffix(extension)
        try:
            if item.video:
                created = item.taken.when if item.taken.from_video else None
                item.note = video.convert(item.source, item.staged, created, progress)
            else:
                item.note = conv.convert(item.source, item.staged, target)
            return
        except video.Stopped:
            raise
        except Exception as error:
            if isinstance(error, OSError) and error.errno is not None:
                raise  # disk full, access denied...: a real I/O problem
            # Never lose a file because it cannot be converted.
            item.staged.unlink(missing_ok=True)
            item.staged = original
            item.failed = True
            item.note = f"could not be converted ({error}), original copied"
    conv.copy(item.source, original)


def _skip_identical(result: Result, existing: list[Path], record: dict[str, list]) -> None:
    """Skip items whose finished file is already there, for when the record was lost."""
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
    """Do everything. New files only appear in the output folder once all of them are ready."""
    check_options(options)
    found = scan(options.input_dir)
    if found.invalid:
        raise RunError("Not a photo or video: " + ", ".join(p.name for p in found.invalid))
    if not found.ok:
        raise RunError("The input folder contains no photos or videos.")

    output = options.output_dir
    output.mkdir(parents=True, exist_ok=True)
    staging = output / STAGING_NAME
    with ThreadPoolExecutor(WORKERS) as pool:
        progress(0, 1, "Reading dates and comparing files ...")
        existing = scan(output)
        record = _read_record(output)
        result = plan(found, existing, record, options, pool)

        if staging.exists():  # left over from an interrupted run
            shutil.rmtree(staging)
        staging.mkdir()
        try:
            total = len(result.added)
            fractions = [0.0] * total  # how much of each file is done; videos can take minutes
            lock = threading.Lock()

            def stage(index: int) -> None:
                def report(fraction: float) -> None:
                    with lock:
                        fractions[index] = fraction
                        ready = sum(f == 1 for f in fractions)
                        text = f"{ready} of {total} files ready"
                        if fraction < 1:
                            text += f", converting {result.added[index].source.name}: {fraction:.0%}"
                        progress(sum(fractions), total, text)

                _stage(result.added[index], staging / str(index), options, lambda f: report(min(f, 0.99)))
                report(1)

            list(pool.map(stage, range(total)))
            _skip_identical(result, [*existing.images, *existing.videos], record)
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
