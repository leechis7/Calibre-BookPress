"""Reading PDFs: change only simple image streams, preserving PDF object numbers."""

import re
from functools import partial
from hashlib import sha256
from io import BytesIO
from math import ceil, hypot

import pymupdf
from PIL import Image, ImageCms

from . import pdf
from .profiles import DEFAULT_REMOVE_PRINT_PROFILE, PROFILES


_UNSUPPORTED = tuple(key for key in pdf._UNVERIFIED_CATALOG_KEYS
                     if key not in ("AcroForm", "OpenAction", "OCProperties"))
_COLOR_MODES = {"/DeviceRGB": "RGB", "/DeviceGray": "L", "/DeviceCMYK": "CMYK"}
_INVERT = bytes(range(255, -1, -1))


def _check_features(doc):
    pdf._check_source(doc)
    catalog = doc.pdf_catalog()

    def key(name):
        return doc.xref_get_key(catalog, name)

    if key("AcroForm")[0] != "null":
        kind, fields = key("AcroForm/Fields")
        if (kind != "array" or fields.replace(" ", "") != "[]"
                or any(key("AcroForm/" + name)[0] != "null" for name in ("XFA", "CO", "SigFlags"))):
            raise ValueError("실제 양식 필드가 있거나 빈 양식인지 확인할 수 없어 원본을 유지합니다.")
    if key("OpenAction")[0] not in ("null", "array"):
        if (key("OpenAction/S") != ("name", "/GoTo") or key("OpenAction/D")[0] == "null"
                or key("OpenAction/Next")[0] != "null"):
            raise ValueError("PDF 열기 동작을 안전하게 검증할 수 없어 원본을 유지합니다.")
    if not pdf._can_verify(doc, catalog_keys=_UNSUPPORTED) or any(page.first_widget for page in doc):
        raise ValueError("양식, 첨부 또는 복잡한 PDF 기능을 검증할 수 없어 원본을 유지합니다.")


def _placements(doc, dpi, progress):
    # A shared image must retain enough pixels for its largest placement, including rotations.
    scales = {}
    for page in doc:
        if any(width * height > 40_000_000 for _, _, width, height, *_ in page.get_images()):
            raise ValueError("너무 큰 PDF 이미지는 안전하게 검증할 수 없어 원본을 유지합니다.")
        for item in page.get_image_info(xrefs=True):
            xref = item["xref"]
            if not xref:
                continue
            a, b, c, d = item["transform"][:4]
            scale = max(hypot(a, b) / item["width"], hypot(c, d) / item["height"]) * dpi / 72
            scales[xref] = max(scales.get(xref, 0), min(scale, 1))
        progress(page.number + 1)
    return scales


def _print_profile(doc):
    # Only use an unambiguous embedded four-channel print profile.
    intents = doc.xref_get_key(doc.pdf_catalog(), "OutputIntents")[1]
    match = re.fullmatch(r"\[\s*(\d+) \d+ R\s*\]", intents)
    if match:
        kind, ref = doc.xref_get_key(int(match[1]), "DestOutputProfile")
        if kind == "xref":
            xref = int(ref.split()[0])
            if doc.xref_get_key(xref, "N") == ("int", "4"):
                return int(match[1]), xref
    return None


def _removable_profile(doc):
    refs = _print_profile(doc)
    if not refs or doc.xref_get_key(refs[0], "S") != ("name", "/GTS_PDFX"):
        return None
    # Do not invalidate a declared archival or print standard.
    info = doc.xref_get_key(-1, "Info")
    if info[0] != "null" and (info[0] != "xref" or any(
            doc.xref_get_key(int(info[1].split()[0]), key)[0] != "null"
            for key in ("GTS_PDFXVersion", "GTS_PDFXConformance"))):
        return None
    metadata = doc.get_xml_metadata().lower()
    if any(marker in metadata for marker in ("pdfaid", "pdfxid", "gts_pdfx", "pdfa/ns/id")):
        return None
    return refs


def _color_transform(doc):
    refs = _print_profile(doc)
    if not refs:
        return None
    profile = ImageCms.ImageCmsProfile(BytesIO(doc.xref_stream(refs[1])))
    return ImageCms.buildTransformFromOpenProfiles(
        profile, ImageCms.createProfile("sRGB"), "CMYK", "RGB",
        renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
        flags=ImageCms.Flags.BLACKPOINTCOMPENSATION if hasattr(ImageCms, "Flags")
        else ImageCms.FLAGS["BLACKPOINTCOMPENSATION"],
    )


def _encode(doc, xref, scale, quality, transform):
    def value(key):
        return doc.xref_get_key(xref, key)[1]

    kind, color = doc.xref_get_key(xref, "ColorSpace")
    mode = _COLOR_MODES.get(color)
    if kind == "xref":
        color = doc.xref_object(int(color.split()[0]))
    icc = re.fullmatch(r"\[\s*/ICCBased\s*(\d+) \d+ R\s*\]", color)
    if icc:
        # Retain the original ICCBased reference and encode samples in its native space.
        mode = {"1": "L", "3": "RGB"}.get(doc.xref_get_key(int(icc[1]), "N")[1])
    if (not mode or value("BitsPerComponent") != "8"
            or value("Filter") not in ("null", "/FlateDecode", "/DCTDecode")
            or value("DecodeParms") not in ("null", "<<>>")
            or any(value(key) != "null" for key in ("Decode", "Mask", "ImageMask",
                                                    "SMaskInData", "Alternates", "F"))):
        return None
    # A separate soft mask stays byte-identical and at its original resolution.
    if value("SMask") != "null":
        scale = 1
    if scale <= 0:
        return None
    pixmap = pymupdf.Pixmap(doc, xref)
    if pixmap.alpha or pixmap.n != len(mode):
        return None
    samples = pixmap.samples
    convert = (mode == "CMYK" and transform is not None and value("Intent") == "/RelativeColorimetric"
               and value("SMask/Matte") == "null")
    if mode == "CMYK" and not convert:
        # Pillow writes inverted Adobe CMYK. PDF DeviceCMYK without /Decode uses ink amounts.
        samples = samples.translate(_INVERT)
    image = Image.frombytes(mode, (pixmap.width, pixmap.height), samples)
    if convert:
        image = ImageCms.applyTransform(image, transform)
    if scale < 1:
        image = image.resize(tuple(ceil(side * scale) for side in image.size), Image.Resampling.LANCZOS)
    data = BytesIO()
    image.save(data, "JPEG", quality=quality, optimize=True, subsampling=2 if scale < 1 else 0)
    if data.tell() >= len(doc.xref_stream_raw(xref)):
        return None
    return image.size, data.getvalue(), convert


def _rewrite(doc, scales, profile):
    changed = {}
    transform = _color_transform(doc)
    for xref, scale in scales.items():
        candidate = _encode(doc, xref, scale, profile.quality, transform)
        if candidate is None:
            continue
        (width, height), data, convert = candidate
        doc.update_stream(xref, data, compress=False)
        doc.xref_set_key(xref, "Filter", "/DCTDecode")
        if convert:
            doc.xref_set_key(xref, "ColorSpace", "/DeviceRGB")
        doc.xref_set_key(xref, "Width", str(width))
        doc.xref_set_key(xref, "Height", str(height))
        changed[xref] = (_dictionary(doc, xref), sha256(data).digest())
    return changed


def _dictionary(doc, xref):
    # MuPDF moves /Type to the front when serializing dictionaries.
    return {key: doc.xref_get_key(xref, key) for key in doc.xref_get_keys(xref)}


def _same_object(source, result, xref, changed):
    # Keeping xrefs stable also lets us check indirect actions, layer state, empty forms,
    # alternate views and hidden content that a page render alone cannot cover.
    if xref in changed:
        return (_dictionary(result, xref), sha256(result.xref_stream_raw(xref)).digest()) == changed[xref]
    old, new = source.xref_object(xref), result.xref_object(xref)
    same = old == new
    if not same and old.startswith("<<") and new.startswith("<<"):
        same = _dictionary(source, xref) == _dictionary(result, xref)
    if not source.xref_is_stream(xref):
        return not result.xref_is_stream(xref) and same
    if source.xref_get_key(xref, "Type")[1] in ("/ObjStm", "/XRef"):
        return True  # Storage tables are rebuilt. Their individual objects are checked separately.
    if not result.xref_is_stream(xref):
        return False
    if same:
        return source.xref_stream_raw(xref) == result.xref_stream_raw(xref)
    # Deflating a previously uncompressed stream may change only its filter and byte length.
    keys = set(source.xref_get_keys(xref)) | set(result.xref_get_keys(xref))
    if (source.xref_get_key(xref, "DecodeParms")[1] == "<<>>"
            and result.xref_get_key(xref, "DecodeParms")[0] == "null"):
        keys.discard("DecodeParms")
    return (source.xref_get_key(xref, "Filter")[0] == "null"
            and result.xref_get_key(xref, "Filter")[1] == "/FlateDecode"
            and all(source.xref_get_key(xref, k) == result.xref_get_key(xref, k)
                    for k in keys - {"Length", "Filter"})
            and source.xref_stream(xref) == result.xref_stream(xref))


def _verify_objects(source, result, *, changed, removed=None):
    _check_features(result)
    if (source.pdf_catalog() != result.pdf_catalog()
            or source.xref_get_key(-1, "Info") != result.xref_get_key(-1, "Info")
            or source.get_ocgs() != result.get_ocgs() or source.get_layers() != result.get_layers()
            or source.get_layer() != result.get_layer()):
        raise pdf.InvalidPDFResult("PDF 문서 정보 또는 레이어 설정이 달라졌습니다.")
    for xref in range(1, source.xref_length()):
        if removed and xref == source.pdf_catalog():
            expected = _dictionary(source, xref)
            del expected["OutputIntents"]
            actual = _dictionary(result, xref)
            if actual.pop("OutputIntents", ("null", "null"))[0] != "null" or actual != expected:
                raise pdf.InvalidPDFResult("인쇄용 프로필 외에 PDF 문서 설정이 달라졌습니다.")
            continue
        if removed and xref in removed:
            # Garbage collection leaves a shared profile intact. Never remove that reference.
            if result.xref_object(xref) != "null":
                raise pdf.InvalidPDFResult("다른 PDF 객체가 인쇄용 프로필을 사용합니다.")
            continue
        if not _same_object(source, result, xref, changed):
            raise pdf.InvalidPDFResult(f"PDF 객체 {xref}의 내용 또는 연결이 달라졌습니다.")


def _save_candidate(source, destination, scales, profile, removed):
    with pymupdf.open(source) as doc:
        # The input profile is still needed to interpret CMYK samples during conversion.
        changed = _rewrite(doc, scales, profile)
        if removed:
            doc.xref_set_key(doc.pdf_catalog(), "OutputIntents", "null")
        options = {"raise_on_repair": True} if pymupdf.pymupdf_version_tuple >= (1, 27) else {}
        doc.save(destination, garbage=1 if removed else 0, no_new_id=True, deflate=True,
                 deflate_images=True, deflate_fonts=True, use_objstms=1, compression_effort=100, **options)
    return changed


def compress_ebook_pdf(source, destination, progress, *, remove_print_profile=DEFAULT_REMOVE_PRINT_PROFILE):
    profile = PROFILES["ebook"]
    try:
        original = pymupdf.open(source)
    except pymupdf.FileDataError as exc:
        raise ValueError("PDF를 열 수 없습니다. 파일 형식과 손상 여부를 확인하세요.") from exc
    with original:
        _check_features(original)
        count = original.page_count
        total = 2 * count + 2
        progress(0, total)
        scales = _placements(original, profile.dpi, lambda done: progress(done, total))
        removed = _removable_profile(original) if remove_print_profile else None
        note = None
        if original.xref_get_key(original.pdf_catalog(), "OutputIntents")[0] != "null":
            note = "인쇄용 색상 프로필 유지" if not remove_print_profile else "색상 프로필 유지 (제거 대상 아님)"
        # Retry from the source after a rejected removal. Never recompress an already lossy candidate.
        offset = count + 1

        def verified(n):
            nonlocal offset
            offset = max(offset, count + 1 + n)
            progress(offset, total)

        for refs in ((removed, None) if removed else (None,)):
            changed = _save_candidate(source, destination, scales, profile, refs)
            progress(offset, total)
            try:
                pdf._verify_result(original, destination, True, verified,
                                   ebook_check=partial(_verify_objects, changed=changed, removed=refs))
            except pdf.InvalidPDFResult:
                if not refs:
                    raise
                note = "인쇄용 색상 프로필 유지 (제거본 검증 미통과)"
                continue
            progress(total, total)
            return "인쇄용 색상 프로필 제거" if refs else note
