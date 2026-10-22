"""Receipt photos: shrunk once on upload, and memory handed back afterwards.

A 12 MP phone photo decodes to ~36 MB of pixels, and Pillow needs a few
copies of it on the way to a thumbnail: ~120 MB at the peak. glibc keeps
that memory in the process after it's freed, so a single upload used to
leave the app ~120 MB fatter for good.
"""

import ctypes
import ctypes.util
import io

from PIL import Image, ImageOps, UnidentifiedImageError

# The model downscales anything larger anyway, and the API rejects images over
# 5 MB — so this is both what is kept on disk and what is sent.
MAX_IMAGE_EDGE = 1568


def shrink(raw: bytes) -> bytes | None:
    """The photo as a JPEG no larger than MAX_IMAGE_EDGE; None if it isn't an image."""
    try:
        with Image.open(io.BytesIO(raw)) as img:
            # Let libjpeg decode at 1/2, 1/4 or 1/8 scale right away, never
            # below the target: 4-16x less memory than decoding the full photo.
            # It needs the target in the photo's own proportions.
            scale = MAX_IMAGE_EDGE / max(img.size)
            if scale < 1:
                img.draft("RGB", (int(img.width * scale), int(img.height * scale)))
            img = ImageOps.exif_transpose(img)
            img.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE))
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="JPEG", quality=85)
            return buf.getvalue()
    except (UnidentifiedImageError, OSError):
        return None


_libc = ctypes.CDLL(ctypes.util.find_library("c"))


def release_memory() -> None:
    """Give freed memory back to the OS (glibc only; a no-op elsewhere)."""
    trim = getattr(_libc, "malloc_trim", None)
    if trim is not None:
        trim(0)
