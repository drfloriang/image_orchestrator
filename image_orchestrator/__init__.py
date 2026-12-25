"""Sort, rename, deduplicate and homogenize a folder of photos and videos, fully locally."""

import pi_heif
from PIL import Image

__version__ = "0.1.0"

pi_heif.register_heif_opener()
# Large panoramas are legitimate input; only refuse absurd sizes (error above 1 gigapixel).
Image.MAX_IMAGE_PIXELS = 500_000_000
