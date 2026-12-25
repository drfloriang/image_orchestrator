# Third-party licences

Everything used is open source. Bundled in `ImageOrchestrator.exe`:

| Component | Licence | Source |
|---|---|---|
| Python, Tkinter | PSF-2.0 | https://github.com/python/cpython |
| Tcl/Tk | TCL (BSD-style) | https://www.tcl-lang.org |
| Pillow (and the codecs listed in its licence file) | MIT-CMU | https://github.com/python-pillow/Pillow |
| pi-heif | BSD-3-Clause | https://github.com/bigcat88/pillow_heif |
| libheif (in pi-heif) | LGPL-3.0 | https://github.com/strukturag/libheif |
| libde265 (in pi-heif) | LGPL-3.0 | https://github.com/strukturag/libde265 |
| FFmpeg 9.1, LGPL build (and the libraries it contains) | LGPL-3.0 | https://github.com/FFmpeg/FFmpeg/tree/b19b76de55, built by https://github.com/FFmpeg-Builds/FFmpeg-Builds |
| OpenH264 (in FFmpeg) | BSD-2-Clause | https://github.com/cisco/openh264 |
| PyInstaller bootloader | GPL-2.0-or-later with an exception allowing any licence for the bundled app | https://github.com/pyinstaller/pyinstaller |

Only for development: pytest (MIT).

When distributing the executable, include this file and the LGPL-3.0 text. The LGPL also requires that users can
replace libheif, libde265 and FFmpeg; `build.ps1` together with the source code makes that possible.
`pillow-heif`, the variant that can write HEIC, is deliberately not used: it bundles the GPL-licensed x265 encoder.
For the same reason, FFmpeg is the LGPL build and not the PyAV package, which bundles x264 and x265.

H.264, HEVC and AAC are covered by patents in some countries, independent of these licences. Check this before
distributing the executable widely.
