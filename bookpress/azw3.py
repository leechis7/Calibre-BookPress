"""Optimize image records in standalone KF8 books without rebuilding the book."""

from collections.abc import Callable
from os import fstat
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from struct import pack_into, unpack_from
from typing import BinaryIO

from PIL import Image

from .diagnostics import CompressionError
from .images import optimize_image


_PDB_HEADER_SIZE = 78
_RECORD_ENTRY_SIZE = 8  # 32-bit absolute offset, then record attributes and ID
_NO_RECORD = 0xFFFFFFFF
_MAX_METADATA_BYTES = 16 * 1024 * 1024
_MAX_IMAGE_BYTES = 64 * 1024 * 1024
_COPY_CHUNK = 1024 * 1024
_JPEG_HEADER = b"\xff\xd8\xff"
_JPEG_END = b"\xff\xd9"
_PNG_HEADER = b"\x89PNG\r\n\x1a\n"
_PNG_END = b"\x00\x00\x00\x00IEND\xaeB`\x82"
_INVALID_BOOK = "AZW3 파일의 레코드 표 또는 메타데이터가 손상되었습니다."
_UNSUPPORTED_BOOK = "독립 KF8 형식의 AZW3만 지원합니다."


def _read(book: BinaryIO, length: int) -> bytes:
    data = book.read(length)
    if len(data) != length:
        raise ValueError(_INVALID_BOOK)
    return data


def _copy(book: BinaryIO, out: BinaryIO, length: int) -> None:
    while length:
        data = _read(book, min(length, _COPY_CHUNK))
        out.write(data)
        length -= len(data)


def _record_table(book: BinaryIO) -> tuple[bytes, bytearray, list[int]]:
    header = _read(book, _PDB_HEADER_SIZE)
    if header[60:68] != b"BOOKMOBI":
        raise ValueError(_UNSUPPORTED_BOOK)
    # Resource databases, AppInfo/SortInfo blocks and chained tables use other offsets.
    attributes = unpack_from(">H", header, 32)[0]
    if attributes & 1 or any(unpack_from(">II", header, 52)) or unpack_from(">I", header, 72)[0]:
        raise ValueError("지원하지 않는 AZW3 레코드 표입니다.")
    count = unpack_from(">H", header, 76)[0]
    table = bytearray(_read(book, count * _RECORD_ENTRY_SIZE))
    offsets = [unpack_from(">I", table, index)[0] for index in range(0, len(table), _RECORD_ENTRY_SIZE)]
    offsets.append(fstat(book.fileno()).st_size)
    if not count or offsets[0] < book.tell() or any(a > b for a, b in zip(offsets, offsets[1:])):
        raise ValueError(_INVALID_BOOK)
    return header, table, offsets


def _image_records(metadata: bytes, count: int) -> tuple[int, set[int], bool]:
    if len(metadata) < 132:
        raise ValueError(_INVALID_BOOK)
    if metadata[16:20] != b"MOBI" or unpack_from(">I", metadata, 36)[0] != 8:
        raise ValueError(_UNSUPPORTED_BOOK)
    if unpack_from(">H", metadata, 12)[0]:
        raise ValueError("DRM이 적용된 AZW3는 지원하지 않습니다.")

    # Record zero starts with a 16-byte PalmDOC header, followed by MOBI and EXTH.
    mobi_end = 16 + unpack_from(">I", metadata, 20)[0]
    if not 132 <= mobi_end <= len(metadata):
        raise ValueError(_INVALID_BOOK)
    text_count = unpack_from(">H", metadata, 8)[0]
    first_resource = unpack_from(">I", metadata, 108)[0]
    if text_count >= count or (first_resource != _NO_RECORD and not text_count < first_resource <= count):
        raise ValueError(_INVALID_BOOK)

    protected = set()
    fixed_layout = False
    if unpack_from(">I", metadata, 128)[0] & 0x40:  # EXTH present
        cursor = mobi_end + 12
        if cursor > len(metadata) or metadata[mobi_end:mobi_end + 4] != b"EXTH":
            raise ValueError(_INVALID_BOOK)
        length, fields = unpack_from(">II", metadata, mobi_end + 4)
        end = mobi_end + length
        if not cursor <= end <= len(metadata):
            raise ValueError(_INVALID_BOOK)
        for _ in range(fields):
            if cursor + 8 > end:
                raise ValueError(_INVALID_BOOK)
            field, size = unpack_from(">II", metadata, cursor)
            if size < 8 or cursor + size > end:
                raise ValueError(_INVALID_BOOK)
            value = metadata[cursor + 8:cursor + size]
            cursor += size
            if field in (121, 201, 202):  # KF8 boundary, cover, thumbnail
                if len(value) != 4:
                    raise ValueError(_INVALID_BOOK)
                index = unpack_from(">I", value)[0]
                if index == _NO_RECORD:
                    continue
                if field == 121:
                    raise ValueError(_UNSUPPORTED_BOOK)
                if first_resource + index >= count:
                    raise ValueError(_INVALID_BOOK)
                protected.add(first_resource + index)
            elif field in (122, 132):  # Fixed layout or region magnification
                fixed_layout |= value.strip(b"\x00 \t\r\n").lower() == b"true"
    return first_resource, protected, fixed_layout


def _write_image(book: BinaryIO, out: BinaryIO, length: int, mode: str, *, resize: bool):
    prefix = _read(book, min(8, length))
    if prefix.startswith((_JPEG_HEADER, _PNG_HEADER)):
        data = prefix + _read(book, length - len(prefix))
        # Accept ordinary images, including the trailing zero padding used by some writers.
        image = data.rstrip(b"\x00")
        end = _PNG_END if prefix.startswith(_PNG_HEADER) else _JPEG_END
        if image.endswith(end):
            optimized = optimize_image(image, mode, resize=resize)
            if len(optimized) < len(image):
                encoded = optimized + data[len(image):]
                out.write(encoded)
                return sha256(encoded).digest()
        out.write(data)
    else:
        out.write(prefix)
        _copy(book, out, length - len(prefix))


def compress_azw3(
    source: Path, destination: Path, mode: str, progress: Callable[[int, int], None]
) -> None:
    with source.open("rb") as book:
        header, table, offsets = _record_table(book)
        count = len(offsets) - 1
        metadata_length = offsets[1] - offsets[0]
        if metadata_length > _MAX_METADATA_BYTES:
            raise ValueError("AZW3 메타데이터가 너무 큽니다.")
        book.seek(offsets[0])
        first_resource, protected, fixed_layout = _image_records(_read(book, metadata_length), count)
        book.seek(_PDB_HEADER_SIZE + len(table))
        changed = {}
        progress(0, count)
        with destination.open("wb") as out:
            out.write(header)
            out.write(table)
            _copy(book, out, offsets[0] - book.tell())
            for index, (start, end) in enumerate(zip(offsets, offsets[1:])):
                pack_into(">I", table, index * _RECORD_ENTRY_SIZE, out.tell())
                length = end - start
                if mode != "lossless" and index >= first_resource and index not in protected and length <= _MAX_IMAGE_BYTES:
                    digest = _write_image(book, out, length, mode, resize=not fixed_layout)
                    if digest:
                        changed[index] = digest
                else:
                    _copy(book, out, length)
                progress(index + 1, count)
            out.seek(_PDB_HEADER_SIZE)
            out.write(table)
        _verify_records(book, destination, header, table, offsets, changed)


def _verify_records(book, destination, header, table, offsets, changed):
    def mismatch():
        raise CompressionError("azw3_records", "압축한 AZW3 레코드가 일치하지 않습니다.", "verify")

    with destination.open("rb") as saved:
        try:
            result_header, result_table, positions = _record_table(saved)
        except ValueError:
            mismatch()
        if header != result_header or table != result_table or positions[0] != offsets[0]:
            mismatch()
        book.seek(saved.tell())
        for i, end in enumerate(offsets):
            if i - 1 in changed:
                data = _read(saved, positions[i] - saved.tell())
                if sha256(data).digest() != changed[i - 1]:
                    mismatch()
                try:
                    with Image.open(BytesIO(data), formats=("JPEG", "PNG")) as image:
                        image.load()
                except (OSError, ValueError, SyntaxError):
                    mismatch()
                book.seek(end)
            else:
                if positions[i] - saved.tell() != end - book.tell():
                    mismatch()
                while book.tell() < end:
                    n = min(_COPY_CHUNK, end - book.tell())
                    if _read(book, n) != _read(saved, n):
                        mismatch()
