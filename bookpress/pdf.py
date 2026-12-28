"""PDF optimization without rendering pages to bitmaps."""

from collections.abc import Callable
from pathlib import Path

import pymupdf
from PIL import Image, ImageChops, ImageStat
from pymupdf import mupdf

from .profiles import PROFILES, Profile


_PAGE_BOXES = ("mediabox", "cropbox", "artbox", "bleedbox", "trimbox")
_PASSIVE_ANNOTATIONS = frozenset({
    pymupdf.PDF_ANNOT_TEXT, pymupdf.PDF_ANNOT_FREE_TEXT, pymupdf.PDF_ANNOT_HIGHLIGHT,
    pymupdf.PDF_ANNOT_UNDERLINE, pymupdf.PDF_ANNOT_STRIKE_OUT, pymupdf.PDF_ANNOT_SQUIGGLY,
    pymupdf.PDF_ANNOT_LINE, pymupdf.PDF_ANNOT_SQUARE, pymupdf.PDF_ANNOT_CIRCLE,
    pymupdf.PDF_ANNOT_POLYGON, pymupdf.PDF_ANNOT_POLY_LINE, pymupdf.PDF_ANNOT_INK,
    pymupdf.PDF_ANNOT_STAMP, pymupdf.PDF_ANNOT_CARET, pymupdf.PDF_ANNOT_POPUP,
})
# The page checks below cannot establish equivalence for these interactive PDF features.
_UNVERIFIED_CATALOG_KEYS = ("AcroForm", "AF", "OCProperties", "Collection", "StructTreeRoot",
                            "AA", "OpenAction", "Names/JavaScript", "Names/Renditions")
_RENDER_EDGE = 640
# Measure differences in RGB sample levels. Small variations are expected with lossy JPEG.
_MAX_MEAN_DIFFERENCE = 8
_MAX_TILE_DIFFERENCE = 28
_MAX_COVER_COLOR_DIFFERENCE = 48


class InvalidPDFResult(ValueError):
    """A compressed PDF did not preserve a checked property of the source."""
    stage = "verify"

    def __init__(self, message, code="pdf_structure"):
        super().__init__(message)
        self.code = code


class RenderFailures(InvalidPDFResult):
    """Recoverable only when all non-visual checks have succeeded."""

    def __init__(self, pages):
        self.pages = pages
        super().__init__(f"PDF {pages[0] + 1}쪽 등 {len(pages)}쪽의 렌더링이 달라졌습니다.", "pdf_render")


def _check_source(doc: pymupdf.Document) -> None:
    if not doc.is_pdf:
        raise ValueError("PDF 형식이 아닌 파일입니다.")
    # An owner password can restrict editing even if the file opens without a prompt.
    if doc.needs_pass or doc.xref_get_key(-1, "Encrypt")[0] != "null":
        raise ValueError("암호화되었거나 편집이 제한된 PDF는 압축할 수 없습니다.")
    if doc.is_repaired or not doc.page_count:
        raise ValueError("PDF 구조가 손상되었거나 페이지가 없습니다.")

    signed = doc.get_sigflags() > 0 or doc.xref_get_key(doc.pdf_catalog(), "Perms")[0] != "null"
    if not signed and doc.is_form_pdf:
        signed = any(
            widget.is_signed
            for page in doc
            for widget in page.widgets(types=(pymupdf.PDF_WIDGET_TYPE_SIGNATURE,))
        )
    if signed:
        raise ValueError("전자 서명 보호를 위해 서명된 PDF는 건너뜁니다.")


def _can_verify(doc: pymupdf.Document, *, catalog_keys=_UNVERIFIED_CATALOG_KEYS, attachments=False) -> bool:
    catalog = doc.pdf_catalog()
    if (not attachments and doc.embfile_count()) or any(doc.xref_get_key(catalog, key)[0] != "null" for key in catalog_keys):
        return False
    for page in doc:
        if doc.xref_get_key(page.xref, "AA")[0] != "null" or doc.xref_get_key(page.xref, "AF")[0] != "null":
            return False
        for annotation in page.annots() or ():
            if (annotation.type[0] not in _PASSIVE_ANNOTATIONS
                    or any(doc.xref_get_key(annotation.xref, key)[0] != "null" for key in ("A", "AA", "AF"))):
                return False
    return True


def _rewrite_images(doc: pymupdf.Document, profile: Profile) -> None:
    # Bicubic resampling reaches the requested DPI more closely than the
    # default integer subsampling steps. Leave 1-bit text scans untouched.
    options = mupdf.PdfImageRewriterOptions()
    for kind in ("color_lossy", "color_lossless", "gray_lossy", "gray_lossless"):
        prefix = f"{kind}_image_"
        setattr(options, prefix + "recompress_method", mupdf.FZ_RECOMPRESS_JPEG)
        setattr(options, prefix + "recompress_quality", str(profile.quality))
        setattr(options, prefix + "subsample_method", mupdf.FZ_SUBSAMPLE_BICUBIC)
        setattr(options, prefix + "subsample_threshold", profile.dpi + 1)
        setattr(options, prefix + "subsample_to", profile.dpi)
    doc.rewrite_images(options=options)


def _stable_link(link):
    # Compacting the xref table changes object numbers, not the link destination.
    return {key: value for key, value in link.items() if key != "xref"}


def _navigation(doc):
    toc = [(level, title, page, _stable_link(link)) for level, title, page, link in doc.get_toc(simple=False)]
    return toc, doc.get_page_labels(), doc.resolve_names()


def _book_metadata(doc):
    metadata = {key: value for key, value in doc.metadata.items() if key not in {"format", "producer", "modDate"}}
    return metadata, doc.get_xml_metadata()


def _annotation_content(page):
    return [(annotation.type, annotation.rect, annotation.info, annotation.flags, annotation.vertices,
             annotation.colors, annotation.border, annotation.opacity, annotation.is_open)
            for annotation in page.annots() or ()]


def _page_images(page, lossy):
    images = page.get_image_info(hashes=not lossy)
    if lossy:
        return [(image["bbox"], image["transform"], image["bpc"] == 1, image.get("has-mask")) for image in images]
    return [(image["bbox"], image["transform"], image["width"], image["height"], image["bpc"],
             image.get("has-mask"), image["digest"]) for image in images]


def _looks_like_cover(page):
    if page.number != 0 or page.parent.page_count < 2 or len(page.get_text().strip()) > 400:
        return False
    # Use a grid so overlapping artwork and tiles outside the page don't inflate coverage.
    boxes = [pymupdf.Rect(item["bbox"]) * page.rotation_matrix for item in page.get_image_info()]
    width, height = page.rect.width, page.rect.height
    covered = sum(
        any((width * (x + 0.5) / 8, height * (y + 0.5) / 8) in box for box in boxes)
        for x in range(8) for y in range(8)
    )
    return covered >= 32


def _same_render(before, after, lossy, *, high_resolution=False, cover=False):
    edge = max(before.rect.width, before.rect.height)
    if edge <= 0:
        return False
    scale = min(2, 2400 / edge) if high_resolution else min(1, _RENDER_EDGE / edge)
    matrix = pymupdf.Matrix(scale, scale)
    original = before.get_pixmap(matrix=matrix, colorspace=pymupdf.csRGB)
    compressed = after.get_pixmap(matrix=matrix, colorspace=pymupdf.csRGB)
    if (original.width, original.height) != (compressed.width, compressed.height):
        return False
    original_samples, compressed_samples = original.samples, compressed.samples
    if original_samples == compressed_samples:
        return True
    if not lossy:
        return False
    size = (original.width, original.height)
    source = Image.frombytes("RGB", size, original_samples)
    result = Image.frombytes("RGB", size, compressed_samples)
    difference = ImageChops.difference(source, result)
    if max(ImageStat.Stat(difference).mean) > _MAX_MEAN_DIFFERENCE:
        return False
    # Regional means catch a blank image or missing region on an otherwise unchanged page.
    grid = tuple((side + 15) // 16 for side in size)
    tiles = difference.resize(grid, Image.Resampling.BOX)
    peak = max(high for _, high in tiles.getextrema())
    if peak <= _MAX_TILE_DIFFERENCE:
        return True
    if not cover or peak > _MAX_COVER_COLOR_DIFFERENCE:
        return False
    # Allow a local hue shift on the cover while retaining the original brightness limit.
    luminance = ImageChops.difference(source.convert("L"), result.convert("L"))
    return luminance.resize(grid, Image.Resampling.BOX).getextrema()[1] <= _MAX_TILE_DIFFERENCE


def _text_runs(page):
    # The drawing sequence numbers change when many paths become one image.
    return [{k: v for k, v in run.items() if k != "seqno"} for run in page.get_texttrace()]


def _verify_page(before, after, lossy, *, cover=False, ebook=False, rasterized=0):
    if before.rotation != after.rotation or any(getattr(before, box) != getattr(after, box) for box in _PAGE_BOXES):
        raise InvalidPDFResult("PDF 페이지 크기 또는 방향이 달라졌습니다.")
    if rasterized:
        if _text_runs(before) != _text_runs(after) or before.get_text("words") != after.get_text("words"):
            raise InvalidPDFResult("그림 변환 후 PDF 본문 또는 텍스트 위치가 달라졌습니다.")
    elif ebook:
        # All referenced streams are separately verified. Exact program bytes
        # avoid materializing millions of vector segments as Python objects.
        if before.read_contents() != after.read_contents() or before.get_texttrace() != after.get_texttrace():
            raise InvalidPDFResult("PDF 본문 또는 그리기 명령이 달라졌습니다.", "pdf_content")
    elif before.get_texttrace() != after.get_texttrace() or before.get_drawings(extended=True) != after.get_drawings(extended=True):
        raise InvalidPDFResult("PDF 본문 텍스트 또는 벡터 그림이 달라졌습니다.")
    if not lossy and before.read_contents() != after.read_contents():
        raise InvalidPDFResult("무손실 압축 후 PDF 페이지 내용이 달라졌습니다.")
    if ([_stable_link(link) for link in before.get_links()] != [_stable_link(link) for link in after.get_links()]
            or _annotation_content(before) != _annotation_content(after)):
        raise InvalidPDFResult("PDF 페이지의 링크 또는 주석이 달라졌습니다.", "pdf_links")
    original = _page_images(before, lossy)
    saved = _page_images(after, lossy)
    if rasterized:
        # The new image operators may only interleave existing placements.
        remaining = iter(saved)
        if len(saved) != len(original) + rasterized or any(item not in remaining for item in original):
            raise InvalidPDFResult("그림 변환 후 PDF 이미지 배치가 달라졌습니다.", "pdf_placement")
    elif original != saved:
        raise InvalidPDFResult("PDF 이미지 배치가 달라졌습니다.", "pdf_placement")
    if not ebook and not _same_render(before, after, lossy, cover=cover):
        raise InvalidPDFResult("PDF 페이지의 렌더링을 확인할 수 없습니다.")


def _ebook_render(before, after, cover):
    return (_same_render(before, after, True, cover=cover)
            and _same_render(before, after, True, high_resolution=True, cover=cover))


def _verify_result(source, destination, lossy, page_verified, *, ebook_check=None, vectors=None):
    with pymupdf.open(destination) as result:
        if not result.is_pdf or result.page_count != source.page_count or result.is_repaired:
            raise InvalidPDFResult("압축한 PDF의 구조 또는 페이지 수를 확인할 수 없습니다.")
        if _navigation(source) != _navigation(result) or _book_metadata(source) != _book_metadata(result):
            raise InvalidPDFResult("압축한 PDF의 목차, 페이지 번호 또는 메타데이터가 달라졌습니다.", "pdf_navigation")
        if ebook_check is not None:
            ebook_check(source, result)
        failures = []
        for index in range(source.page_count):
            before, after = source[index], result[index]
            cover = ebook_check is not None and _looks_like_cover(before)
            rasterized = vectors[index][2] if vectors and index in vectors else 0
            _verify_page(before, after, lossy, cover=cover, ebook=ebook_check is not None, rasterized=rasterized)
            if ebook_check is not None:
                if before.xref != after.xref or before.get_text() != after.get_text():
                    raise InvalidPDFResult(f"PDF {index + 1}쪽의 순서 또는 본문이 달라졌습니다.", "pdf_text")
                if not lossy:
                    if not (_same_render(before, after, False)
                            and _same_render(before, after, False, high_resolution=True)):
                        raise InvalidPDFResult("무손실 PDF 화면이 달라졌습니다.", "pdf_render")
                elif not _ebook_render(before, after, cover):
                    failures.append(index)
            page_verified(index + 1)
        if source.is_repaired:
            raise ValueError("원본 PDF를 읽는 중 손상이 발견되었습니다.")
        if result.is_repaired:
            raise InvalidPDFResult("압축한 PDF를 읽는 중 구조 복구가 필요했습니다.")
        if failures:
            raise RenderFailures(failures)


def _save_candidate(source, destination, profile):
    with pymupdf.open(source) as doc:
        if profile is not None:
            _rewrite_images(doc, profile)
        options = {"raise_on_repair": True} if pymupdf.pymupdf_version_tuple >= (1, 27) else {}
        doc.save(destination, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True,
                 use_objstms=1, compression_effort=80, **options)


def compress_pdf(
    source: Path,
    destination: Path,
    mode: str,
    progress: Callable[[int, int], None],
) -> str | bool:
    progress(0, 1)
    try:
        with pymupdf.open(source) as original:
            _check_source(original)
            if not _can_verify(original):
                progress(1, 1)
                return False
            total = original.page_count + 3
            progress(1, total)
            retried = False
            profile = None if mode == "lossless" else PROFILES[mode]
            try:
                _save_candidate(source, destination, profile)
                progress(2, total)
                _verify_result(original, destination, profile is not None, lambda done: progress(done + 2, total))
            except (InvalidPDFResult, pymupdf.FileDataError, mupdf.FzErrorBase, RuntimeError) as exc:
                if profile is None:
                    raise InvalidPDFResult("압축한 PDF의 내용이나 구조를 확인할 수 없습니다.") from exc
                retried = True
                _save_candidate(source, destination, None)
                # Start the retry with clean rendering state for both documents.
                with pymupdf.open(source) as retry_original:
                    _verify_result(retry_original, destination, False, lambda done: None)
            progress(total, total)
            return "lossless" if profile is None or retried else mode
    except pymupdf.FileDataError as exc:
        raise ValueError("PDF를 열 수 없습니다. 파일 형식과 손상 여부를 확인하세요.") from exc
    except mupdf.FzErrorBase as exc:
        raise ValueError(f"PDF 처리 중 오류가 발생했습니다. {exc}") from exc
