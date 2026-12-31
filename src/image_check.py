"""Upload validation and image quality gate."""
import io
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 40_000_000
MIN_SIDE = 400
MAX_SIDE = 1600
# Tune these three on your own photos.
MIN_SHARPNESS = 40.0
MIN_BRIGHTNESS = 40.0
MAX_BRIGHTNESS = 225.0


@dataclass
class Checked:
    jpeg: bytes
    sharpness: float
    brightness: float


class ImageRejected(ValueError):
    pass


def check_image(data: bytes) -> Checked:
    """Return a cleaned JPEG (rotated, resized, metadata removed) or raise ImageRejected."""
    if len(data) > MAX_BYTES:
        raise ImageRejected("The file is larger than 8 MB.")
    try:
        image = Image.open(io.BytesIO(data))
        if image.format not in ("JPEG", "PNG", "WEBP"):
            raise ImageRejected("Use a JPG, PNG or WEBP photo.")
        if image.width * image.height > MAX_PIXELS:
            raise ImageRejected("The image has too many pixels. Resize it below 40 MP.")
        image = ImageOps.exif_transpose(image).convert("RGB")
    except ImageRejected:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ImageRejected("The file is not a readable image.") from exc

    if min(image.size) < MIN_SIDE:
        raise ImageRejected(f"Too small. The shorter side must be at least {MIN_SIDE} px.")
    image.thumbnail((MAX_SIDE, MAX_SIDE))

    gray = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2GRAY)
    brightness = float(gray.mean())
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    if brightness < MIN_BRIGHTNESS:
        raise ImageRejected("The photo is too dark. Add light and retake it.")
    if brightness > MAX_BRIGHTNESS:
        raise ImageRejected("The photo is overexposed. Reduce glare and retake it.")
    if sharpness < MIN_SHARPNESS:
        raise ImageRejected("The photo is blurry. Hold the camera steady and focus on the weld.")

    out = io.BytesIO()
    image.save(out, "JPEG", quality=90)
    return Checked(out.getvalue(), sharpness, brightness)
