"""Work out when a photo or video was taken, as a point in time comparable across time zones."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import IntEnum
from pathlib import Path

from PIL import Image

from .video import Video

EXIF_IFD, GPS_IFD = 0x8769, 0x8825
# (date tag, offset tag, sub-second tag): original, digitized
CAPTURE_TAGS = [(0x9003, 0x9011, 0x9291), (0x9004, 0x9012, 0x9292)]

FILENAME_DATE = re.compile(
    r"(?<!\d)((?:19|20)\d\d)[-_.]?([01]\d)[-_.]?([0-3]\d)"
    r"(?:[-_ T.]|\sat\s)+([0-2]\d)[-_.:h]?([0-5]\d)[-_.:m]?([0-5]\d)(?:[._]?(\d{3}))?(?!\d)"
)


class Source(IntEnum):
    """Where the time came from, most reliable first."""

    EXIF_OFFSET = 1
    GPS = 2
    EXIF_ASSUMED_ZONE = 3
    VIDEO_OFFSET = 4
    VIDEO_UTC = 5
    VIDEO_ASSUMED_ZONE = 6
    FILENAME = 7
    FILE_MODIFIED = 8

    @property
    def label(self) -> str:
        return {
            1: "EXIF with time zone",
            2: "EXIF + GPS time",
            3: "EXIF, Windows time zone",
            4: "Video with time zone",
            5: "Video, UTC",
            6: "Video, Windows time zone",
            7: "File name",
            8: "File modified date",
        }[self.value]


@dataclass(frozen=True)
class Taken:
    when: datetime  # always timezone-aware, in the local zone of the recording where known
    source: Source

    @property
    def reliable(self) -> bool:
        return self.source is not Source.FILE_MODIFIED

    @property
    def from_video(self) -> bool:
        return self.source in {Source.VIDEO_OFFSET, Source.VIDEO_UTC, Source.VIDEO_ASSUMED_ZONE}


def _text(value) -> str:
    if isinstance(value, bytes):
        value = value.decode("ascii", "ignore")
    return str(value or "").strip("\0 ")


def parse_exif_date(value, subsec=None) -> datetime | None:
    """Parse an EXIF date; unset camera clocks (0000:00:00 ...) give None."""
    try:
        parsed = datetime.strptime(_text(value)[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None
    digits = _text(subsec)
    if digits.isdecimal():
        parsed = parsed.replace(microsecond=int(digits[:6].ljust(6, "0")))
    return parsed


def parse_offset(value) -> timezone | None:
    match = re.fullmatch(r"([+-])(\d\d):?(\d\d)|Z", _text(value))
    if not match:
        return None
    if match[0] == "Z":
        return timezone.utc
    delta = timedelta(hours=int(match[2]), minutes=int(match[3]))
    if delta > timedelta(hours=14):
        return None
    return timezone(-delta if match[1] == "-" else delta)


def gps_utc(gps: dict) -> datetime | None:
    """GPSDateStamp + GPSTimeStamp, which are UTC by definition."""
    try:
        day = datetime.strptime(_text(gps.get(29)), "%Y:%m:%d")
        hours, minutes, seconds = (float(v) for v in gps[7])
        return (day + timedelta(hours=hours, minutes=minutes, seconds=seconds)).replace(tzinfo=timezone.utc)
    except (KeyError, TypeError, ValueError, ZeroDivisionError, OverflowError):
        return None


def _offset_from_gps(local: datetime, utc: datetime) -> timezone | None:
    """Real zones are multiples of 15 min, so rounding absorbs a slightly stale GPS fix."""
    quarters = round((local - utc.replace(tzinfo=None)) / timedelta(minutes=15))
    return timezone(timedelta(minutes=15 * quarters)) if abs(quarters) <= 14 * 4 else None


def from_filename(name: str) -> datetime | None:
    match = FILENAME_DATE.search(name)
    if not match:
        return None
    try:
        parsed = datetime(*(int(g) for g in match.groups()[:6]), int(match[7] or 0) * 1000)
    except ValueError:
        return None
    # iPhone exports (..._iOS) and Google Pixel photos (PXL_...) name files in UTC.
    if name.upper().startswith("PXL_") or re.search(r"_iOS\b", name, re.IGNORECASE):
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone()  # the time zone Windows is set to


def read_taken(path: Path) -> Taken:
    """Best available capture time. Without zone information, the Windows time zone is assumed."""
    exif_ifd, gps_ifd = {}, {}
    try:
        with Image.open(path) as im:
            exif = im.getexif()
            exif_ifd, gps_ifd = exif.get_ifd(EXIF_IFD), exif.get_ifd(GPS_IFD)
    except Exception:  # broken metadata must not stop the run
        pass

    gps = gps_utc(gps_ifd)
    local = None
    for date_tag, offset_tag, subsec_tag in CAPTURE_TAGS:
        parsed = parse_exif_date(exif_ifd.get(date_tag), exif_ifd.get(subsec_tag))
        if parsed is None:
            continue
        if offset := parse_offset(exif_ifd.get(offset_tag)):
            return Taken(parsed.replace(tzinfo=offset), Source.EXIF_OFFSET)
        local = local or parsed

    if gps:
        if local is None:
            return Taken(gps, Source.GPS)
        if offset := _offset_from_gps(local, gps):
            return Taken(local.replace(tzinfo=offset), Source.GPS)
    if local:
        return Taken(local.astimezone(), Source.EXIF_ASSUMED_ZONE)
    return _from_file(path)


def parse_video_date(value: str | None) -> datetime | None:
    """Parse a date from a video's metadata; unset clocks (1904, 1970) give None."""
    try:
        parsed = datetime.fromisoformat((value or "").split(";")[0].strip())
    except ValueError:
        return None
    return parsed if parsed.year > 1980 else None


def read_video_taken(path: Path, video: Video) -> Taken:
    apple = parse_video_date(video.tags.get("com.apple.quicktime.creationdate"))
    if apple and apple.tzinfo:
        return Taken(apple, Source.VIDEO_OFFSET)
    if created := parse_video_date(video.tags.get("creation_time")):
        if created.tzinfo:
            return Taken(created.astimezone(), Source.VIDEO_UTC)
        return Taken(created.astimezone(), Source.VIDEO_ASSUMED_ZONE)
    return _from_file(path)


def _from_file(path: Path) -> Taken:
    if named := from_filename(path.name):
        return Taken(named, Source.FILENAME)
    return Taken(datetime.fromtimestamp(path.stat().st_mtime).astimezone(), Source.FILE_MODIFIED)
