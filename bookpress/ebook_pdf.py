"""Reading PDFs: verify image and drawing changes against the original."""

import re
from dataclasses import dataclass, field
from functools import partial
from math import hypot
from time import monotonic

import pymupdf

from . import pdf, pdf_images, pdf_integrity, pdf_vectors
from .diagnostics import CompressionError, selection
from .pdf_integrity import dictionary as _dictionary, fingerprint as _fingerprint
from .profiles import DEFAULT_RASTERIZE_VECTORS, DEFAULT_REMOVE_PRINT_PROFILE, EBOOK_TIMEOUT, PROFILES


_UNSUPPORTED = tuple(key for key in pdf._UNVERIFIED_CATALOG_KEYS
                     if key not in ("AcroForm", "OpenAction", "OCProperties", "StructTreeRoot"))


def _check_features(doc, *, automatic=False):
    pdf._check_source(doc)
    catalog = doc.pdf_catalog()

    def key(name):
        return doc.xref_get_key(catalog, name)

    pdf_integrity.check_tags(doc)
    forms = False
    if key("AcroForm")[0] != "null":
        kind, fields = key("AcroForm/Fields")
        forms = fields.replace(" ", "") != "[]"
        if (kind != "array" or any(key("AcroForm/" + name)[0] != "null" for name in ("XFA", "CO", "SigFlags"))
                or (forms and not (automatic and pdf_integrity.passive_fields(doc, fields)))):
            raise CompressionError("pdf_form", "실제 양식 필드가 있거나 빈 양식인지 확인할 수 없어 원본을 유지합니다.")
    if key("OpenAction")[0] not in ("null", "array"):
        if (key("OpenAction/S") != ("name", "/GoTo") or key("OpenAction/D")[0] == "null"
                or key("OpenAction/Next")[0] != "null"):
            raise CompressionError("pdf_open_action", "PDF 열기 동작을 안전하게 검증할 수 없어 원본을 유지합니다.")
    if not pdf._can_verify(doc, catalog_keys=_UNSUPPORTED, attachments=automatic) or (
            not forms and any(page.first_widget for page in doc)):
        reason = next((name for name in _UNSUPPORTED if key(name)[0] != "null"), "주석·양식·첨부")
        raise CompressionError("pdf_unsupported", f"{reason} 기능을 검증할 수 없어 원본을 유지합니다.")
    if doc.embfile_count():
        pdf_integrity.attachments(doc)
    return forms or bool(doc.embfile_count())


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


@dataclass
class Changes:
    objects: dict = field(default_factory=dict)
    images: dict = field(default_factory=dict)
    vectors: dict = field(default_factory=dict)
    converted: int = 0
    repacked: int = 0
    reused: int = 0

    def record(self, doc, *refs):
        for ref in refs:
            self.objects[ref] = _fingerprint(doc, ref)

    def summary(self):
        return [f"{label} {n}개" for label, n in (
            ("CMYK → RGB", self.converted),
            ("마스크 동시 축소", sum(bool(mask) for mask in self.images.values())),
            ("그리기 스트림 재압축", self.repacked),
            ("그리기 스트림 재사용", self.reused),
            ("벡터 그림 변환", sum(entry[2] for entry in self.vectors.values())),
        ) if n]


def _rewrite(doc, scales, profile):
    changed = Changes()
    output = _print_profile(doc)
    cache = {}
    counts, masks = pdf_vectors.references(doc)
    for xref, scale in scales.items():
        if xref in masks:
            # A mask that is also drawn separately must never be JPEG encoded.
            continue
        candidate = pdf_images.encode(doc, xref, scale, profile.quality, output and output[1], cache, counts)
        if candidate is None:
            continue
        (width, height), data, convert, mask = candidate
        changed.images[xref] = mask[0] if mask else None
        for ref, stream in [(xref, data)] + ([mask] if mask else []):
            doc.update_stream(ref, stream, compress=False)
            doc.xref_set_key(ref, "Filter", "/DCTDecode" if ref == xref else "/FlateDecode")
            doc.xref_set_key(ref, "Width", str(width))
            doc.xref_set_key(ref, "Height", str(height))
            if ref == xref and convert:
                doc.xref_set_key(ref, "ColorSpace", "/DeviceRGB")
                changed.converted += 1
            changed.record(doc, ref)
    return changed, counts


def _verify_objects(source, result, *, changed, removed=None, passive=False):
    try:
        features = _check_features(result, automatic=passive)
    except ValueError as exc:
        raise pdf.InvalidPDFResult(str(exc), getattr(exc, "code", "pdf_features")) from exc
    if features != passive:
        raise pdf.InvalidPDFResult("PDF 양식 또는 첨부 구성이 달라졌습니다.", "pdf_features")
    pdf_integrity.verify_tags(source, result)
    if passive and pdf_integrity.attachments(source) != pdf_integrity.attachments(result):
        raise pdf.InvalidPDFResult("PDF 첨부 파일이 달라졌습니다.", "pdf_attachment")
    if (source.pdf_catalog() != result.pdf_catalog()
            or source.xref_get_key(-1, "Info") != result.xref_get_key(-1, "Info")
            or source.get_ocgs() != result.get_ocgs() or source.get_layers() != result.get_layers()
            or source.get_layer() != result.get_layer()):
        raise pdf.InvalidPDFResult("PDF 문서 정보 또는 레이어 설정이 달라졌습니다.")
    for index, (ref, _, _) in changed.vectors.items():
        old = source[index].read_contents()
        new = result[index].read_contents()
        if (source.xref_get_key(ref, "StructParents") != result.xref_get_key(ref, "StructParents")
                or re.findall(rb"/MCID\s*\d+", old) != re.findall(rb"/MCID\s*\d+", new)):
            raise pdf.InvalidPDFResult("그림 변환 중 PDF 태그 연결이 달라졌습니다.")
    for xref in changed.objects:
        if xref >= source.xref_length() and _fingerprint(result, xref) != changed.objects[xref]:
            raise pdf.InvalidPDFResult("추가한 그림 또는 투명도 마스크가 달라졌습니다.")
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
        diff = pdf_integrity.difference(source, result, xref, changed.objects)
        if diff:
            raise pdf.InvalidPDFResult(f"PDF 객체 {xref}의 내용 또는 연결이 달라졌습니다. [{diff}]", diff)


def _save_candidate(source, destination, scales, profile, removed, rasterize, excluded):
    with pymupdf.open(source) as doc:
        # The input profile is still needed to interpret CMYK samples during conversion.
        if profile is None:
            changed = Changes()
        else:
            changed, counts = _rewrite(doc, scales, profile)
            pdf_vectors.optimize(doc, counts, changed, rasterize, excluded)
        if removed:
            doc.xref_set_key(doc.pdf_catalog(), "OutputIntents", "null")
        options = {"raise_on_repair": True} if pymupdf.pymupdf_version_tuple >= (1, 27) else {}
        doc.save(destination, garbage=1 if removed else 0, no_new_id=True, deflate=True,
                 deflate_images=True, deflate_fonts=True, use_objstms=1, compression_effort=100, **options)
    return changed


def _restore(doc, original, ref):
    if original.xref_is_stream(ref):
        doc.update_stream(ref, original.xref_stream_raw(ref), compress=False)
    doc.update_object(ref, original.xref_object(ref))


def _isolate(original, path, changes, failures):
    # Test the failing pages with original objects in a private copy. Each
    # probe reopens the candidate so MuPDF cannot reuse a cached image.
    deadline = monotonic() + 120
    probes = 0
    rejected = set()

    def passes(index, omit):
        nonlocal probes
        probes += 1
        if probes > 96 or monotonic() > deadline:
            raise failures
        with pymupdf.open(path) as trial:
            for ref in omit:
                if ref < 0:
                    page, stream, _ = changes.vectors[-ref - 1]
                    _restore(trial, original, page)
                    _restore(trial, original, stream)
                else:
                    _restore(trial, original, ref)
                    if changes.images[ref]:
                        _restore(trial, original, changes.images[ref])
            before = original[index]
            return pdf._ebook_render(before, trial[index], pdf._looks_like_cover(before))

    for index in failures.pages:
        refs = {xref for xref, *_ in original[index].get_images(full=True) if xref in changes.images}
        if index in changes.vectors:
            refs.add(-index - 1)
        if not refs:
            raise failures
        # First prove the page passes with only these edits reversed, then
        # keep every edit that can be safely reapplied. Shared refs stay out.
        if refs <= rejected or (refs & rejected and passes(index, refs & rejected)):
            continue
        if not passes(index, refs):
            raise failures
        omit = refs.copy()
        for ref in sorted(refs - rejected):
            if len(omit) > 1 and passes(index, omit - {ref}):
                omit.remove(ref)
        rejected.update(omit)
    return {x for x in rejected if x > 0}, {-x - 1 for x in rejected if x < 0}


def _candidate(source, destination, original, progress, mode, *, remove_profile, rasterize, passive, attempts):
    count = original.page_count
    profile = None if mode == "lossless" else PROFILES[mode]
    scales = _placements(original, profile.dpi, progress) if profile else {}
    removed = _removable_profile(original) if remove_profile else None
    note = None
    if original.xref_get_key(original.pdf_catalog(), "OutputIntents")[0] != "null":
        note = "인쇄용 색상 프로필 유지" if not remove_profile else "색상 프로필 유지 (제거 대상 아님)"
    excluded, skipped = set(), set()
    refs = removed
    while True:
        # At most one retry without profile removal and one selective restore.
        # Every attempt opens the original again, never a previous output.
        progress(count)
        selected = {x: scale for x, scale in scales.items() if x not in skipped}
        changed = _save_candidate(source, destination, selected, profile, refs, rasterize, excluded)
        progress(count + 1)
        verify = partial(_verify_objects, changed=changed, removed=refs, passive=passive)
        try:
            pdf._verify_result(original, destination, profile is not None, lambda n: progress(count + 1 + n),
                               vectors=changed.vectors, ebook_check=verify)
        except pdf.InvalidPDFResult as exc:
            attempts.append(dict(mode=mode, stage=exc.stage, code=exc.code, detail=str(exc)))
            if refs:
                refs = None
                note = "색상 프로필 유지 (제거본 검증 미통과)"
                continue
            if mode != "ebook" or not isinstance(exc, pdf.RenderFailures) or skipped or excluded:
                raise
            skipped, excluded = _isolate(original, destination, changed, exc)
            if not skipped and not excluded:
                raise
            continue
        notes = ["인쇄용 색상 프로필 제거" if refs else note, *changed.summary()]
        if skipped or excluded:
            notes.append(f"검증 후 원본 유지 · 이미지 {len(skipped)}개, 벡터 {len(excluded)}쪽")
        if passive:
            notes.append("양식·첨부 보존을 위해 무손실 적용")
        return " · ".join(filter(None, notes)) or None


def compress_ebook_pdf(source, destination, progress, *, remove_print_profile=DEFAULT_REMOVE_PRINT_PROFILE,
                       rasterize_vectors=DEFAULT_RASTERIZE_VECTORS, automatic=False):
    # Workers handle one file. Clear diagnostics left by a previous API call.
    pymupdf.TOOLS.mupdf_warnings()
    deadline = monotonic() + EBOOK_TIMEOUT if automatic else None
    attempts = []
    mode = "ebook"
    last = 0

    def report(done):
        nonlocal last
        if deadline is not None and monotonic() >= deadline:
            raise TimeoutError("PDF 자동 압축 시간이 30분을 초과해 원본을 유지합니다.")
        last = max(last, done)
        progress(last, total)

    while True:
        try:
            original = pymupdf.open(source)
        except pymupdf.FileDataError as exc:
            raise CompressionError("damaged", "PDF를 열 수 없습니다. 파일 형식과 손상 여부를 확인하세요.") from exc
        with original:
            total = 2 * original.page_count + 2
            report(0)
            passive = _check_features(original, automatic=automatic)
            if passive:
                mode = "lossless"
            try:
                note = _candidate(source, destination, original, report, mode,
                                  remove_profile=mode == "ebook" and remove_print_profile,
                                  rasterize=mode == "ebook" and rasterize_vectors, passive=passive, attempts=attempts)
            except pdf.InvalidPDFResult as exc:
                if not automatic or mode == "lossless":
                    exc.attempts = attempts
                    raise
                # Higher quality can fix rendering, never a changed reference.
                mode = "recommended" if mode == "ebook" and isinstance(exc, pdf.RenderFailures) else "lossless"
                continue
            pdf_integrity.check_reader_warnings()
            report(total)
            if not automatic:
                return note
            # Stop as soon as a verified candidate is available. A higher
            # quality encode is not a way to circumvent a savings threshold.
            size = source.stat().st_size
            saved = size - destination.stat().st_size
            attempts.append(dict(mode=mode, stage="verify", code="verified", reduction=100 * saved / size))
            if len(attempts) > 1:
                note = " · ".join(filter(None, (note, f"검증 재시도 {len(attempts) - 1}회")))
            return selection(mode, note, attempts)
