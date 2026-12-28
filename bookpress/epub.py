"""Repack EPUB containers without extracting their contents to the filesystem."""

import posixpath
import shutil
import stat
import zlib
from collections import Counter
from collections.abc import Callable
from contextlib import ExitStack
from copy import copy
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from urllib.parse import unquote
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile, ZipInfo

from PIL import Image

from .epub_links import UnsupportedReferences, publication_media, rewrite_documents
from .images import convert_png_to_jpeg, optimize_image
from .profiles import DEFAULT_EPUB_PNG_TO_JPEG


_MIMETYPE = b"application/epub+zip"
_CONTAINER = "META-INF/container.xml"
_ENCRYPTION = "META-INF/encryption.xml"
_FONT_OBFUSCATION = {
    "http://www.idpf.org/2008/embedding",
    "http://ns.adobe.com/pdf/enc#RC",
}
_IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")
_MAX_BUFFERED_BYTES = 64 * 1024 * 1024


class InvalidOutput(ValueError):
    """The generated EPUB failed validation before publication."""
    code = "epub_integrity"
    stage = "verify"


def _read_xml(book: ZipFile, name: str) -> ElementTree.Element:
    if book.getinfo(name).file_size > 4 * 1024 * 1024:
        raise ValueError("EPUB 관리용 XML 파일이 너무 큽니다.")
    return ElementTree.fromstring(book.read(name))


def _check_encryption(book: ZipFile, names: set[str]) -> None:
    # EPUB permits font obfuscation. Keep these resources and their keys intact.
    if "META-INF/rights.xml" in names or "META-INF/license.lcpl" in names:
        raise ValueError("DRM이 적용된 EPUB은 지원하지 않습니다.")
    if _ENCRYPTION not in names:
        return
    encryption = _read_xml(book, _ENCRYPTION)
    for entry in encryption:
        method = entry.find("{*}EncryptionMethod")
        resource = entry.find("{*}CipherData/{*}CipherReference")
        if (
            method is None
            or method.get("Algorithm") not in _FONT_OBFUSCATION
            or resource is None
        ):
            raise ValueError("암호화된 EPUB은 지원하지 않습니다.")
        name = unquote(resource.get("URI", ""))
        if name not in names or not name.lower().endswith((".otf", ".ttf", ".woff", ".woff2")):
            raise ValueError("EPUB의 난독화된 글꼴 정보를 확인할 수 없습니다.")


def _validate(book: ZipFile, entries: list[ZipInfo]) -> tuple[str, ...]:
    names = set()
    for item in entries:
        name = item.filename
        if (
            not name
            or item.orig_filename != name
            or name in names
            or name.startswith("/")
            or "\\" in name
            or ".." in name.split("/")
            or PureWindowsPath(name).drive
            or stat.S_ISLNK(item.external_attr >> 16)
        ):
            raise ValueError("EPUB에 중복되거나 안전하지 않은 경로가 있습니다.")
        if item.flag_bits & 1:
            raise ValueError("암호화된 EPUB은 지원하지 않습니다.")
        names.add(name)
    if "META-INF/signatures.xml" in names:
        raise ValueError("전자 서명된 EPUB은 지원하지 않습니다.")
    if "mimetype" not in names or _CONTAINER not in names:
        raise ValueError("필수 파일이 없는 EPUB입니다.")
    if book.getinfo("mimetype").file_size != len(_MIMETYPE) or book.read("mimetype") != _MIMETYPE:
        raise ValueError("EPUB의 mimetype이 올바르지 않습니다.")
    _check_encryption(book, names)
    container = _read_xml(book, _CONTAINER)
    packages = tuple(entry.get("full-path", "") for entry in container.findall("{*}rootfiles/{*}rootfile"))
    if not packages or any(name not in names for name in packages):
        raise ValueError("EPUB의 패키지 문서를 찾을 수 없습니다.")
    return packages


def _smaller_image(candidate, original, item):
    # A smaller image can still take more space after the EPUB's ZIP compression.
    return len(candidate) < len(original) and (
        len(candidate) < item.compress_size
        or len(zlib.compress(candidate, level=9, wbits=-15)) < item.compress_size
    )


def _jpeg_name(original, used):
    stem = posixpath.splitext(original)[0]
    name = f"{stem}.jpg"
    number = 2
    while name.casefold() in used:
        name = f"{stem}-{number}.jpg"
        number += 1
    used.add(name.casefold())
    return name


def _prepare_png_conversion(book, entries, media, pngs, mode, scratch, progress):
    renamed, replacements = {}, {}
    references = Counter()
    used = {item.filename.casefold() for item in entries} | {name.casefold() for name in media}
    for index, item in enumerate(pngs, 1):
        name = item.filename
        original = book.read(item)
        jpeg = convert_png_to_jpeg(original, mode)
        if jpeg is not None and _smaller_image(jpeg, original, item):
            target = _jpeg_name(name, used)
            staged = scratch / str(index)
            staged.write_bytes(jpeg)
            renamed[name] = target
            replacements[name] = (target, staged)
        progress(index)
    if renamed:
        documents = rewrite_documents(book, entries, media, renamed, references)
        for index, (name, data) in enumerate(documents, len(pngs) + 1):
            staged = scratch / str(index)
            staged.write_bytes(data)
            replacements[name] = (name, staged)
    return replacements, renamed, references


def _write_entry(book: ZipFile, output: ZipFile, item: ZipInfo, mode: str, replacement=None) -> bool:
    # ZipFile mutates the ZipInfo it writes. Keep the input's offsets and CRC intact.
    info = copy(item)
    if item.filename == "mimetype":
        info.extra = b""
        output.writestr(info, _MIMETYPE, compress_type=ZIP_STORED)
        return False
    if replacement is not None:
        name, staged = replacement
        info.filename = info.orig_filename = name
        if name != item.filename:
            # ZIP extra fields can embed the previous filename.
            info.extra = b""
        output.writestr(info, staged.read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=9)
        return name != item.filename
    if item.file_size > _MAX_BUFFERED_BYTES:
        # Stream large media resources instead of buffering an entire audiobook.
        info.compress_type = ZIP_DEFLATED
        with book.open(item) as source, output.open(info, "w") as target:
            shutil.copyfileobj(source, target, length=1024 * 1024)
        return False
    data = book.read(item)
    recompressed = False
    if mode != "lossless" and item.filename.lower().endswith(_IMAGE_SUFFIXES):
        candidate = optimize_image(data, mode, resize=False)
        if _smaller_image(candidate, data, item):
            data = candidate
            recompressed = True
    method = ZIP_DEFLATED if data else ZIP_STORED
    output.writestr(info, data, compress_type=method, compresslevel=9)
    return recompressed


def _write_archive(book, destination, entries, mode, replacements, progress):
    changed_images = set()
    with ZipFile(destination, "w") as output:
        output.comment = book.comment
        for index, item in enumerate(entries, 1):
            if _write_entry(book, output, item, mode, replacements.get(item.filename)):
                changed_images.add(item.filename)
            progress(index)
    return changed_images


def _verify_archive(book, destination, entries, packages, media, replacements, renamed, references, changed_images):
    try:
        with ZipFile(destination) as output:
            result_entries = output.infolist()
            result_packages = _validate(output, result_entries)
            expected_names = [renamed.get(item.filename, item.filename) for item in entries]
            if (output.namelist() != expected_names or result_packages != packages
                    or result_entries[0].compress_type != ZIP_STORED or output.testzip() is not None):
                raise InvalidOutput("Generated EPUB failed ZIP integrity checks")

            for original, current in zip(entries, result_entries, strict=True):
                name = original.filename
                if name in changed_images:
                    with book.open(original) as before, output.open(current) as after:
                        with Image.open(before) as source_image, Image.open(after) as saved_image:
                            expected_format = "JPEG" if name in renamed else source_image.format
                            if saved_image.size != source_image.size or saved_image.format != expected_format:
                                raise InvalidOutput("Unexpected EPUB image format or dimensions")
                            saved_image.load()
                elif name not in replacements and (current.CRC, current.file_size) != (original.CRC, original.file_size):
                    raise InvalidOutput("An unchanged EPUB resource differs from its source")

            if renamed:
                result_media = publication_media(output, result_packages)
                expected_media = {renamed.get(name, name): {"image/jpeg"} if name in renamed else kinds
                                  for name, kinds in media.items()}
                if result_media != expected_media:
                    raise InvalidOutput("EPUB manifest does not match converted images")
                result_references = Counter()
                for _ in rewrite_documents(output, result_entries, result_media, {}, result_references):
                    pass
                if result_references != references:
                    raise InvalidOutput("EPUB resource references changed unexpectedly")
    except (BadZipFile, OSError, ElementTree.ParseError, ValueError, SyntaxError, zlib.error,
            Image.DecompressionBombError) as exc:
        raise InvalidOutput("압축한 EPUB의 파일과 이미지 참조를 확인할 수 없습니다.") from exc


def compress_epub(
    source: Path, destination: Path, mode: str, progress: Callable[[int, int], None], *,
    png_to_jpeg: bool = DEFAULT_EPUB_PNG_TO_JPEG,
) -> str:
    try:
        with ZipFile(source) as book, ExitStack() as resources:
            entries = book.infolist()
            packages = _validate(book, entries)
            entries.sort(key=lambda item: item.filename != "mimetype")
            media = {}
            if png_to_jpeg and mode != "lossless":
                try:
                    media = publication_media(book, packages)
                except UnsupportedReferences:
                    mode = "lossless"
            pngs = [item for item in entries if media.get(item.filename) == {"image/png"}
                    and item.file_size <= _MAX_BUFFERED_BYTES]
            total = len(entries) + len(pngs) + 1  # Include verification before reporting completion.
            progress(0, total)
            replacements, renamed, references = {}, {}, Counter()
            if pngs:
                scratch = Path(resources.enter_context(TemporaryDirectory(prefix="epub-images-", dir=destination.parent)))
                try:
                    replacements, renamed, references = _prepare_png_conversion(
                        book, entries, media, pngs, mode, scratch, lambda done: progress(done, total)
                    )
                except UnsupportedReferences:
                    mode = "lossless"
            changed_images = _write_archive(
                book, destination, entries, mode, replacements, lambda done: progress(done + len(pngs), total)
            )
            try:
                _verify_archive(book, destination, entries, packages, media, replacements, renamed, references,
                                changed_images)
            except InvalidOutput:
                if mode == "lossless":
                    raise
                # Retain every original resource if a lossy result cannot be verified.
                mode = "lossless"
                _write_archive(book, destination, entries, "lossless", {}, lambda done: None)
                _verify_archive(book, destination, entries, packages, {}, {}, {}, Counter(), set())
            progress(total, total)
            return mode
    except (BadZipFile, ElementTree.ParseError, zlib.error, NotImplementedError) as exc:
        raise ValueError("EPUB 파일이 손상되었거나 지원하지 않는 형식입니다.") from exc
