"""Encode simple PDF images and their optional soft masks as one change."""

from io import BytesIO
from math import ceil
import re
import zlib

import pymupdf
from PIL import Image, ImageCms


_MODES = {"/DeviceRGB": "RGB", "/DeviceGray": "L", "/DeviceCMYK": "CMYK"}
_INVERT = bytes(range(255, -1, -1))
_INTENTS = {"/RelativeColorimetric": 1, "/AbsoluteColorimetric": 3, "/Perceptual": 0, "/Saturation": 2}


def color_transform(doc, ref, intent, cache):
    key = ref, intent
    if key not in cache:
        if len(cache) >= 16:
            return None
        try:
            data = doc.xref_stream(ref)
            if not data or len(data) > 16 * 1024 * 1024 or data[16:20] != b"CMYK":
                return None
            profile = ImageCms.ImageCmsProfile(BytesIO(data))
            cache[key] = ImageCms.buildTransformFromOpenProfiles(
                profile, ImageCms.createProfile("sRGB"), "CMYK", "RGB", renderingIntent=intent,
                flags=ImageCms.Flags.BLACKPOINTCOMPENSATION if hasattr(ImageCms, "Flags")
                else ImageCms.FLAGS["BLACKPOINTCOMPENSATION"],
            )
        except (OSError, ValueError, RuntimeError, ImageCms.PyCMSError):
            cache[key] = None
    return cache[key]


def _soft_mask(doc, ref, size, references):
    def value(key):
        return doc.xref_get_key(ref, key)[1]

    if (references[ref] != 1 or value("Subtype") != "/Image" or value("BitsPerComponent") != "8"
            or value("ColorSpace") != "/DeviceGray" or value("Filter") not in ("null", "/FlateDecode")
            or (value("Width"), value("Height")) != tuple(map(str, size))
            or value("Decode").replace(" ", "") not in ("null", "[01]")
            or value("DecodeParms") not in ("null", "<<>>", "<</Columns 1/Colors 1/Predictor 1/BitsPerComponent 8>>")
            or any(value(k) != "null" for k in ("Matte", "Mask", "SMask", "ImageMask", "F", "OC", "Alternates"))):
        return None
    data = doc.xref_stream(ref)
    if len(data) == size[0] * size[1]:
        return Image.frombytes("L", size, data)


def encode(doc, xref, scale, quality, output_profile, cache, references):
    def value(key):
        return doc.xref_get_key(xref, key)[1]

    kind, color = doc.xref_get_key(xref, "ColorSpace")
    if kind == "xref":
        color = doc.xref_object(int(color.split()[0]))
    mode = _MODES.get(color)
    icc = re.fullmatch(r"\[\s*/ICCBased\s*(\d+) \d+ R\s*\]", color)
    transform = None
    if icc:
        ref = int(icc[1])
        channels = doc.xref_get_key(ref, "N")[1]
        mode = {"1": "L", "3": "RGB", "4": "CMYK"}.get(channels)
        if mode == "CMYK":
            # PDF defaults to relative colorimetric. Never substitute the output
            # intent for an image's own profile or guess a nonstandard range.
            intent = value("Intent")
            if (intent != "null" and intent not in _INTENTS) or doc.xref_get_key(ref, "Range")[0] != "null":
                return None
            transform = color_transform(doc, ref, _INTENTS.get(intent, 1), cache)
            if transform is None:
                return None
    elif mode == "CMYK" and output_profile and value("Intent") == "/RelativeColorimetric":
        transform = color_transform(doc, output_profile, 1, cache)
    if (not mode or scale <= 0 or value("BitsPerComponent") != "8"
            or value("Filter") not in ("null", "/FlateDecode", "/DCTDecode")
            or value("DecodeParms") not in ("null", "<<>>")
            or any(value(key) != "null" for key in ("Decode", "Mask", "ImageMask", "SMaskInData",
                                                    "Alternates", "F", "OC"))):
        return None
    size = int(value("Width")), int(value("Height"))
    target = tuple(ceil(side * scale) for side in size)
    mask = alpha = None
    if value("SMask") != "null":
        if doc.xref_get_key(xref, "SMask")[0] != "xref":
            return None
        mask = int(value("SMask").split()[0])
        alpha = _soft_mask(doc, mask, size, references)
        if alpha is None:
            return None
    pixmap = pymupdf.Pixmap(doc, xref)
    if pixmap.alpha or pixmap.n != len(mode) or (pixmap.width, pixmap.height) != size:
        return None
    samples = pixmap.samples
    if mode == "CMYK" and not transform:
        # Pillow writes inverted Adobe CMYK. /DeviceCMYK without /Decode uses ink amounts.
        samples = samples.translate(_INVERT)
    image = Image.frombytes(mode, size, samples)
    if transform:
        image = ImageCms.applyTransform(image, transform)
    original = len(doc.xref_stream_raw(xref))
    mask_change = None
    if size != target:
        if alpha is not None:
            # Pillow resamples RGBA/LA with premultiplied alpha. Transparent pixels
            # must not bleed their hidden colors into adjacent visible pixels.
            base = image.mode
            if base == "CMYK":
                # Pillow has no CMYKA mode. Resample each ink channel with
                # the same alpha rather than silently converting to RGB.
                bands = []
                for band in image.split():
                    band.putalpha(alpha)
                    resized = band.resize(target, Image.Resampling.LANCZOS)
                    bands.append(resized.getchannel("L"))
                image = Image.merge("CMYK", bands)
            else:
                image.putalpha(alpha)
                resized = image.resize(target, Image.Resampling.LANCZOS)
                image = resized.convert(base)
            mask_change = mask, zlib.compress(resized.getchannel("A").tobytes(), 9)
            original += len(doc.xref_stream_raw(mask))
        else:
            image = image.resize(target, Image.Resampling.LANCZOS)
    data = BytesIO()
    image.save(data, "JPEG", quality=quality, optimize=True, subsampling=0 if alpha or scale == 1 else 2)
    if data.tell() + (len(mask_change[1]) if mask_change else 0) >= original:
        return None
    return target, data.getvalue(), bool(transform), mask_change
