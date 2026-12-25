# Image Orchestrator
![Photos sorted into chronological order](docs/cover.png)

Did you ever have the problem, that images or videos taken from different devices like camera and smartphone, are not sorted in chronological order? For example, if you want to create slideshows, cut videos, or just tidy up your photos? And on top, they were saved in different formats, too? Then this might just be the tool helper you have been looking for.

The image orchestrator sorts a folder of photos and videos by the time they were taken, renames them in one joint order (`image_1.jpg`,
`image_2.mp4`, ...), removes duplicates and converts photos and videos to one format each. It runs entirely on your
Windows PC; everything works offline.

## Simple use

[Download ImageOrchestrator.exe](https://github.com/drfloriang/image_orchestrator/releases/latest/download/ImageOrchestrator.exe)
and double-click it; nothing needs to be installed. Choose an input folder and press **Convert images and videos**.
The executable is not signed, so Windows SmartScreen may show a warning the first time. Click **More info** and then
**Run anyway** to start it.

- **Input folder:** may only contain images (JPEG, PNG, TIFF, WebP, HEIC, AVIF, BMP, GIF) and videos (MP4, MOV,
  3GP, MKV, WebM, AVI, WMV, MPEG, MTS/TS, FLV, OGV); only one of the two kinds is fine. Other files are listed and
  the folder is refused until they are gone. Subfolders are not searched. Input files are never changed.
- **Output folder:** `<input>_sorted` by default, created if needed.
- **Remove duplicates:** leaves out images with identical pixels, even if name, metadata or lossless format
  differ, and videos with identical picture and sound data, even if name, metadata or container differ. Similar
  shots, resized copies and re-compressed copies are kept.
- **Convert all images to:** JPEG or PNG at full resolution, with metadata and colour profile.
  Images already in that format are copied unchanged. JPEG uses quality 95; PNG is lossless but
  much larger for photos. Depth maps and HDR gain maps in HEIC files are not carried over.
- **Convert all videos to MP4:** H.264 and HEVC videos, which most phones and cameras record, are repackaged without
  touching the picture. Others are encoded again as H.264 at the same resolution, which takes longer. MP4 files are
  copied unchanged, whatever codec they contain. Subtitles and sensor data of converted videos are not carried
  over. HEVC videos need the HEVC extension on some Windows PCs.

Files that cannot be converted, or HDR videos that would lose their HDR, are copied in their original format and
marked in the result list.

### How the order is determined

Times are compared as absolute points in time, so photos from different time zones sort correctly. The first
available source is used:

1. EXIF capture time with its time zone
2. EXIF capture time, with the time zone derived from the GPS time
3. EXIF capture time in the time zone Windows is set to
4. Date and time in the file name
5. File modified date: unreliable, so these files go to the end and are marked in the result list

For videos, sources 1 to 3 are replaced by Apple's capture date with time zone and then the creation time stored in the
video. The latter is UTC by definition, but some cameras store local time instead, so their videos can be off by a few
hours. Camcorder files (MTS) are dated by file name or modified date.

### Adding files later

Run again with the same output folder. **Files already in the output folder are never changed, replaced or
deleted**, even if their originals are gone from the input. Files that are already there are skipped, and new
ones are added after the highest existing number. The order is therefore chronological within each run; to sort
everything together again, use a new output folder with all originals in the input.

A file you deleted or edited in the output folder is added again as long as its original is in the input.

To recognize earlier files quickly, the tool keeps a record in `%TEMP%\ImageOrchestrator`. If it gets deleted,
files are recognized by comparing their content instead. Only converted files can then be added twice, if
you also switched to another target format.

## Develop

```powershell
.\build.ps1                                     # creates .venv, vendor\ffmpeg and dist\ImageOrchestrator.exe
.venv\Scripts\python -m pytest                  # run the tests
.venv\Scripts\python -m image_orchestrator      # start from source
.venv\Scripts\python -m image_orchestrator --headless INPUT OUTPUT   # no window, default settings
```

Library licences are listed in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
