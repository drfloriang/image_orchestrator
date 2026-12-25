# Image Orchestrator

Sorts a folder of photos by the time they were taken, renames them (`image_1`, `image_2`, ...), removes
duplicates and converts them to one format. It runs entirely on your Windows PC; nothing is uploaded.

## Use

Double-click `dist\ImageOrchestrator.exe`. Choose an input folder and press **Rearrange images**.
The executable is not signed, so Windows SmartScreen may ask for confirmation the first time.

- **Input folder:** may only contain images (JPEG, PNG, TIFF, WebP, HEIC, AVIF, BMP, GIF). Other files are
  listed and the folder is refused until they are gone. Subfolders are not searched. Input files are never
  changed.
- **Output folder:** `<input>_sorted` by default, created if needed.
- **Remove duplicates:** leaves out images with identical pixels, even if name, metadata or lossless format
  differ. Similar shots, resized copies and re-compressed copies are kept.
- **Convert all images to:** JPEG or PNG at full resolution, with metadata and colour profile.
  Images already in that format are copied unchanged. JPEG uses quality 95; PNG is lossless but
  much larger for photos. Depth maps and HDR gain maps in HEIC files are not carried over.

### How the order is determined

Times are compared as absolute points in time, so photos from different time zones sort correctly. The first
available source is used:

1. EXIF capture time with its time zone
2. EXIF capture time, with the time zone derived from the GPS time
3. EXIF capture time in the time zone Windows is set to
4. Date and time in the file name
5. File modified date: unreliable, so these images go to the end and are marked in the result list

### Adding images later

Run again with the same output folder. **Files already in the output folder are never changed, replaced or
deleted**, even if their originals are gone from the input. Images that are already there are skipped, and new
ones are added after the highest existing number. The order is therefore chronological within each run; to sort
everything together again, use a new output folder with all originals in the input.

An image you deleted or edited in the output folder is added again as long as its original is in the input.

To recognize earlier images quickly, the tool keeps a record in `%TEMP%\ImageOrchestrator`. If it gets deleted,
images are recognized by comparing their content instead. Only converted images can then be added twice, if
you also switched to another target format.

## Develop

```powershell
.\build.ps1                                     # creates .venv and dist\ImageOrchestrator.exe
.venv\Scripts\python -m pytest                  # run the tests
.venv\Scripts\python -m image_orchestrator      # start from source
.venv\Scripts\python -m image_orchestrator --headless INPUT OUTPUT   # no window, default settings
```

Library licences are listed in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
