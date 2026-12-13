"""Optimize e-book images and encode eligible PNGs as JPEG for EPUB."""

from io import BytesIO

from PIL import Image

from .profiles import PROFILES


def _metadata(image):
    return {key: image.info[key] for key in ("icc_profile", "exif", "dpi", "xmp") if key in image.info}


def _encode(image, fmt, options):
    output = BytesIO()
    try:
        image.save(output, format=fmt, **options)
    except OSError:
        if fmt != "JPEG" or not options["optimize"]:
            raise
        # Optimized JPEG encoding can exhaust Pillow's output buffer on detailed scans.
        output = BytesIO()
        image.save(output, format=fmt, **{**options, "optimize": False})
    return output


def _jpeg_options(mode):
    options = {"quality": PROFILES[mode].quality, "optimize": mode != "light"}
    if mode == "light":
        options["subsampling"] = 0
    return options


def convert_png_to_jpeg(data: bytes, mode: str) -> bytes | None:
    if mode == "lossless":
        return None
    try:
        with Image.open(BytesIO(data), formats=("PNG",)) as image:
            if (getattr(image, "is_animated", False) or max(image.size) < 384
                    or image.width * image.height > 48_000_000 or "transparency" in image.info):
                return None
            if image.mode in {"RGBA", "LA"}:
                if image.getextrema()[-1] != (255, 255):
                    return None
                image = image.convert("RGB" if image.mode == "RGBA" else "L")
            if image.mode not in {"RGB", "L"}:
                return None
            output = _encode(image, "JPEG", {**_metadata(image), **_jpeg_options(mode)})
            return output.getvalue() if output.tell() < len(data) else None
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def optimize_image(data: bytes, mode: str, *, resize: bool = True) -> bytes:
    if mode == "lossless":
        return data
    profile = PROFILES[mode]
    try:
        with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as image:
            if getattr(image, "is_animated", False) or image.width * image.height > 48_000_000:
                return data
            if image.mode not in {"RGB", "RGBA", "L", "LA", "P"}:
                return data
            fmt = image.format
            # Avoid re-encoding small UI graphics or altering indexed transparency.
            if max(image.size) < 384 or image.mode == "P" or "transparency" in image.info:
                return data
            options = _metadata(image)
            if resize:
                image.thumbnail((profile.long_edge, profile.long_edge), Image.Resampling.LANCZOS)
            if fmt == "PNG":
                options["optimize"] = True
            elif fmt == "JPEG":
                options.update(_jpeg_options(mode))
            else:
                options["quality"] = profile.quality
            output = _encode(image, fmt, options)
            return output.getvalue() if output.tell() < len(data) else data
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        # A book may contain unsupported or mislabeled images. Keep the original.
        return data
