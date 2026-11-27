"""Validation and bounded rendering for uploaded and embedded raster images."""
from io import BytesIO

from PIL import Image, ImageOps

MAX_PIXELS = 20_000_000
MAX_SIDE = 1800


def open_image(data: bytes, formats: tuple[str, ...] | None = None) -> Image.Image:
    try:
        with Image.open(BytesIO(data), formats=formats) as source:
            if source.width * source.height > MAX_PIXELS or getattr(source, "n_frames", 1) != 1:
                raise ValueError("Image is too large or has multiple frames.")
            source.load()
            return ImageOps.exif_transpose(source).convert("RGB")
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Image could not be decoded.") from exc


def render_image(image: Image.Image) -> bytes:
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    result = BytesIO()
    image.save(result, format="JPEG", quality=86)
    return result.getvalue()
