"""Everything that needs FFmpeg: recognize, inspect, fingerprint and convert videos.

FFmpeg runs as a separate program. Its LGPL build is used, which has no GPL encoders (x264, x265).
"""

import errno
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

TARGETS = {"MP4": ".mp4"}

# FFmpeg container name -> file extensions in use, the first one being the default.
CONTAINERS = {
    "mov": (".mov",),
    "matroska": (".mkv", ".webm"),
    "avi": (".avi",),
    "asf": (".wmv", ".asf"),
    "mpeg": (".mpg", ".mpeg", ".vob"),
    "mpegts": (".ts", ".mts", ".m2ts"),
    "flv": (".flv",),
    "ogg": (".ogv", ".ogg"),
}
# Still images that share the MOV/MP4 file structure.
IMAGE_BRANDS = {"heic", "heix", "heim", "heis", "hevc", "hevx", "mif1", "msf1", "avif", "avis", "crx"}
LOSSLESS_CODECS = {"h264", "hevc"}  # can be moved into an MP4 file as they are
MP4_AUDIO = {"aac", "mp3", "ac3", "eac3"}
HDR_TRANSFERS = {"smpte2084", "arib-std-b67"}

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_encoding = threading.Lock()  # one encoder already uses several processor cores
_stopping = threading.Event()
_running: set[subprocess.Popen] = set()
_running_lock = threading.Lock()


class Stopped(Exception):
    """The program is being closed."""


@dataclass(frozen=True)
class Video:
    extension: str  # what the file should be called without conversion
    duration: float | None
    bit_rate: int | None
    tags: dict[str, str]
    stream: dict  # the main picture stream, as described by ffprobe
    audio: list[dict] = field(default_factory=list)

    @property
    def rotation(self) -> int:
        return next((int(d["rotation"]) for d in self.stream.get("side_data_list", []) if "rotation" in d), 0)


# --- Running FFmpeg ---------------------------------------------------------------------------


def stop_all() -> None:
    """Abort all current and future work; used when the window is closed."""
    _stopping.set()
    with _running_lock:
        for process in _running:
            process.kill()


def check_stopped() -> None:
    if _stopping.is_set():
        raise Stopped("The program is closing.")


@lru_cache
def _tool(name: str) -> str:
    if bundle := getattr(sys, "_MEIPASS", None):
        folder = Path(bundle)
    else:
        folder = Path(__file__).parent.parent / "vendor" / "ffmpeg"
    if (folder / f"{name}.exe").is_file():
        return str(folder / f"{name}.exe")
    if found := shutil.which(name):
        return found
    raise FileNotFoundError(f"{name} was not found. Run build.ps1 once to download FFmpeg.")


def _url(path: Path) -> str:
    return f"file:{path}"  # nothing in a file name can be mistaken for an option or a protocol


def _run(command: list[str], on_line: Callable[[str], None]) -> int:
    process = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
        creationflags=_NO_WINDOW,
    )
    with _running_lock:
        _running.add(process)
    try:
        if _stopping.is_set():
            process.kill()
        with process.stdout:
            for line in process.stdout:
                on_line(line.strip())
        code = process.wait()
    except BaseException:
        process.kill()
        raise
    finally:
        with _running_lock:
            _running.discard(process)
    check_stopped()
    return code


# --- Inspection -------------------------------------------------------------------------------


def _extension(container: str, brand: str, suffix: str) -> str:
    if container == "mov" and brand and brand != "qt":
        return ".3gp" if brand.startswith("3g") else ".mp4"
    known = CONTAINERS[container]
    return suffix if suffix in known else known[0]


@lru_cache(maxsize=10_000)
def _probe(path: Path, _size: int, _modified: int) -> Video | None:
    entries = (
        "format=format_name,duration,bit_rate:format_tags:stream=index,codec_type,codec_name,width,height,"
        "pix_fmt,field_order,avg_frame_rate,color_transfer,channels:stream_tags=creation_time"
        ":stream_disposition=attached_pic:stream_side_data=rotation"
    )
    command = [_tool("ffprobe"), "-v", "quiet", "-protocol_whitelist", "file"]
    command += ["-format_whitelist", ",".join(CONTAINERS), "-show_entries", entries, "-of", "json", _url(path)]
    done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, creationflags=_NO_WINDOW)
    try:
        info = json.loads(done.stdout.decode("utf-8", "replace"))
        container = info["format"]["format_name"].split(",")[0]
    except (ValueError, KeyError):
        return None
    tags = {k.lower(): v for k, v in info["format"].get("tags", {}).items()}
    brand = tags.get("major_brand", "").strip().lower()
    streams = info.get("streams", [])
    # A picture attached to a music file is not a video.
    pictures = [
        s
        for s in streams
        if s.get("codec_type") == "video" and s.get("width") and not s.get("disposition", {}).get("attached_pic")
    ]
    if done.returncode or container not in CONTAINERS or brand in IMAGE_BRANDS or not pictures:
        return None
    if created := pictures[0].get("tags", {}).get("creation_time"):
        tags.setdefault("creation_time", created)
    duration, bit_rate = info["format"].get("duration"), info["format"].get("bit_rate")
    return Video(
        extension=_extension(container, brand, path.suffix.lower()),
        duration=float(duration) if duration else None,
        bit_rate=int(bit_rate) if bit_rate else None,
        tags=tags,
        stream=pictures[0],
        audio=[s for s in streams if s.get("codec_type") == "audio"],
    )


def probe(path: Path) -> Video | None:
    """Describe a video, or return None if the file is not one. Decided by content."""
    stat = path.stat()
    return _probe(path, stat.st_size, stat.st_mtime_ns)


def shape(path: Path) -> tuple:
    """Properties that identical videos share, from the header only."""
    video = probe(path)
    return video.stream.get("codec_name"), video.stream["width"], video.stream["height"], video.rotation


def content_hash(path: Path) -> str:
    """Fingerprint of the compressed picture and sound, independent of container and metadata."""
    video = probe(path)
    maps = [a for s in [video.stream, *video.audio] for a in ("-map", f"0:{s['index']}")]
    lines = []
    command = [_tool("ffmpeg"), "-v", "error", "-nostdin", "-protocol_whitelist", "file,pipe", "-i", _url(path)]
    command += [*maps, "-c", "copy", "-f", "streamhash", "-hash", "sha256", "pipe:1"]
    code = _run(command, lines.append)
    hashes = [m[1] for line in lines if (m := re.match(r"\d+,\s*(\d+, [0-9a-f]{64})", line))]
    if code or len(hashes) != 1 + len(video.audio):
        raise ValueError("unreadable video")
    return " ".join(hashes)


# --- Conversion -------------------------------------------------------------------------------


def _frame_rate(video: Video) -> float:
    try:
        count, seconds = video.stream["avg_frame_rate"].split("/")
        rate = int(count) / int(seconds)
    except (KeyError, ValueError, ZeroDivisionError):
        return 30
    return min(rate, 120) if rate > 0 else 30


def _encoder(video: Video) -> list[str]:
    """H.264 at a data rate generous enough to look like the original."""
    if video.stream.get("color_transfer") in HDR_TRANSFERS:
        raise ValueError("HDR would be lost")
    rate = video.stream["width"] * video.stream["height"] * _frame_rate(video) * 0.2
    if video.bit_rate:  # no point in inflating a video that never had that much detail
        rate = min(rate, 3 * video.bit_rate)
    filters = ["pad=ceil(iw/2)*2:ceil(ih/2)*2"]  # H.264 needs even dimensions
    if video.stream.get("field_order", "unknown") not in {"progressive", "unknown"}:
        filters.insert(0, "bwdif=mode=send_frame")  # the encoder cannot store interlaced video
    return [
        *("-c:v", "libopenh264", "-b:v", str(int(max(rate, 2_000_000)))),
        *("-vf", ",".join(filters), "-pix_fmt", "yuv420p"),
    ]  # fmt: skip


def _convert(
    source: Path, video: Video, destination: Path, picture: list[str], created: datetime | None, progress
) -> str:
    audio = [s for s in video.audio if s.get("codec_name", "unknown") not in {"unknown", "none"}]
    if video.audio and not audio:
        raise ValueError("unknown audio format")
    command = [_tool("ffmpeg"), "-v", "error", "-nostdin", "-y", "-progress", "pipe:1", "-nostats"]
    command += ["-protocol_whitelist", "file,pipe", "-fflags", "+genpts", "-i", _url(source)]
    command += ["-map", f"0:{video.stream['index']}", *picture]
    for number, stream in enumerate(audio):
        command += ["-map", f"0:{stream['index']}"]
        if stream["codec_name"] in MP4_AUDIO:
            command += [f"-c:a:{number}", "copy"]
        else:
            rate = min(128 * (stream.get("channels") or 2), 512)
            command += [f"-c:a:{number}", "aac", f"-b:a:{number}", f"{rate}k"]
    # Apple's own tags (capture date with time zone, location) need a special way of storing them.
    apple = any(tag.startswith("com.") for tag in video.tags)
    command += ["-map_metadata", "0", "-movflags", "+faststart" + "+use_metadata_tags" * apple]
    if created:
        command += ["-metadata", f"creation_time={created.astimezone(timezone.utc):%Y-%m-%dT%H:%M:%S.%fZ}"]
    command += ["-strict", "unofficial", "-f", "mp4", _url(destination)]  # unofficial: Dolby Vision data

    errors: deque[str] = deque(maxlen=20)

    def on_line(line: str) -> None:
        key, _, value = line.partition("=")
        if key == "out_time_us":
            if value.isdecimal() and video.duration:
                progress(min(int(value) / 1e6 / video.duration, 1.0))
        elif not re.fullmatch(r"[a-z0-9_]+=\s*\S*", line):  # everything else in the progress report
            errors.append(line)

    if _run(command, on_line):
        if any("No space left on device" in line for line in errors):
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        raise ValueError(errors[0] if errors else "unknown FFmpeg error")
    written = probe(destination)
    if written is None or len(written.audio) != len(audio):
        raise ValueError("the result is incomplete")
    if video.duration and (written.duration or 0) < video.duration * 0.98 - 1:
        raise ValueError("the video is damaged")
    return "an audio track in an unknown format was left out" if len(audio) < len(video.audio) else ""


def convert(
    source: Path,
    destination: Path,
    created: datetime | None = None,
    progress: Callable[[float], None] = lambda fraction: None,
) -> str:
    """Write `source` as MP4, without re-encoding if possible. Returns a note for the user."""
    video = probe(source)
    note = None
    codec = video.stream.get("codec_name")
    if codec in LOSSLESS_CODECS:
        # Apple and Windows players expect HEVC to be labelled hvc1.
        picture = ["-c:v", "copy", *(["-tag:v", "hvc1"] if codec == "hevc" else [])]
        try:
            note = _convert(source, video, destination, picture, created, progress)
        except ValueError:
            pass  # e.g. missing time information in old AVI files; encoding again repairs that
    if note is None:
        encoder = _encoder(video)
        with _encoding:
            check_stopped()
            note = _convert(source, video, destination, encoder, created, progress)
    stat = source.stat()
    os.utime(destination, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    return note
