"""Conservative PDF comparisons for the xref-preserving reading engine."""

from hashlib import sha256
import re
import zlib

import pymupdf

from .diagnostics import CompressionError
from .pdf import InvalidPDFResult


def dictionary(doc, ref):
    # MuPDF may move /Type to the front on serialization.
    return {key: doc.xref_get_key(ref, key) for key in doc.xref_get_keys(ref)}


def fingerprint(doc, ref):
    data = doc.xref_stream_raw(ref)
    return dictionary(doc, ref), None if data is None else sha256(data).digest()


def _decoded(raw, keys):
    # Only prove equivalence for complete, reversible encodings. In particular,
    # do not compare two tolerant decoder error results as if both were blank.
    if keys.get("DecodeParms", ("null", ""))[1] not in ("", "null", "<<>>"):
        return None
    codec = keys.get("Filter", ("null", "null"))[1]
    if codec == "null":
        return raw
    if codec not in ("/FlateDecode", "[/FlateDecode]"):
        return None
    try:
        decoder = zlib.decompressobj()
        data = decoder.decompress(raw, 128 * 1024 * 1024)
        if decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail:
            return data
    except zlib.error:
        return None


def _valid_length(doc, length, raw):
    if not length:
        return False
    kind, value = length
    if kind == "xref":
        # LibreOffice commonly uses an indirect integer here. MuPDF writes
        # that length inline, but the original object must still be intact.
        value = doc.xref_object(int(value.split()[0]))
    elif kind != "int":
        return False
    return value == str(len(raw))


def difference(source, result, ref, changed):
    if ref in changed:
        return None if fingerprint(result, ref) == changed[ref] else "pdf_changed_object"
    old, new = source.xref_object(ref), result.xref_object(ref)
    stream = source.xref_is_stream(ref)
    if stream and source.xref_get_key(ref, "Type")[1] in ("/ObjStm", "/XRef"):
        # These are storage containers. Check their logical members individually.
        if new == "null" or (result.xref_is_stream(ref)
                             and result.xref_get_key(ref, "Type")[1] in ("/ObjStm", "/XRef")):
            return None
        return "pdf_storage"
    if stream != result.xref_is_stream(ref):
        return "pdf_stream_type"
    if not stream and old == new:
        return None
    if not (old.startswith("<<") and new.startswith("<<")):
        return "pdf_reference" if " R" in old or " R" in new else "pdf_value"
    if stream:
        left, right = source.xref_stream_raw(ref), result.xref_stream_raw(ref)
        if old == new and left == right:
            length = source.xref_get_key(ref, "Length")
            return None if _valid_length(source, length, left) else "pdf_length"
    a, b = dictionary(source, ref), dictionary(result, ref)
    if stream:
        old_length, new_length = a.get("Length"), b.get("Length")
        if old_length != new_length and new_length and new_length[0] == "xref":
            return "pdf_reference"
        if not (_valid_length(source, old_length, left) and _valid_length(result, new_length, right)):
            return "pdf_length"
        other = (a.keys() | b.keys()) - {"Length", "Filter", "DecodeParms"}
        if all(a.get(k) == b.get(k) for k in other):
            if left == right and all(a.get(k) == b.get(k) for k in ("Filter", "DecodeParms")):
                return None
            first, second = _decoded(left, a), _decoded(right, b)
            if first is None or second is None:
                return "pdf_filter"
            return None if first == second else "pdf_decoded_stream"
    if a == b:
        return None
    for key in a.keys() | b.keys():
        if a.get(key) != b.get(key) and any(d.get(key, ("",))[0] == "xref" for d in (a, b)):
            return "pdf_reference"
    return "pdf_dictionary"


def check_reader_warnings():
    # MuPDF may finish rendering after discarding a malformed structure tree.
    # Matching pixels from two such renders do not establish a safe result.
    warnings = pymupdf.TOOLS.mupdf_warnings().lower()
    if "structure tree broken" in warnings or "no common ancestor in structure tree" in warnings:
        raise CompressionError("pdf_tags", "PDF 태그 구조를 온전히 읽지 못해 원본을 유지합니다.", "verify")
    if any(marker in warnings for marker in ("format error:", "syntax error:", "repairing pdf")):
        raise CompressionError("damaged", "PDF 검증 중 구조 손상이 발견되어 원본을 유지합니다.", "verify")


def check_tags(doc):
    root = doc.xref_get_key(doc.pdf_catalog(), "StructTreeRoot")
    if root[0] == "null":
        return
    if root[0] == "xref":
        ref = int(root[1].split()[0])
        if (doc.xref_get_key(ref, "Type")[1] == "/StructTreeRoot"
                and doc.xref_get_key(ref, "K")[0] in ("xref", "array", "dict")
                and doc.xref_get_key(ref, "ParentTree")[0] in ("dict", "xref")
                and any(doc.xref_get_key(ref, "ParentTree/" + k)[0] in ("array", "xref")
                        for k in ("Nums", "Kids"))):
            return
    raise CompressionError("pdf_tags", "PDF 태그와 본문 연결을 검증할 수 없어 원본을 유지합니다.")


def verify_tags(source, result):
    # The full object pass separately verifies all indirect nodes, including
    # the number tree, structure elements, RoleMap, ClassMap and metadata.
    root = source.xref_get_key(source.pdf_catalog(), "StructTreeRoot")
    if root[0] == "null":
        return
    if result.xref_get_key(result.pdf_catalog(), "StructTreeRoot") != root:
        raise InvalidPDFResult("PDF 구조 트리 참조가 달라졌습니다.", "pdf_tags")
    ref = int(root[1].split()[0])
    if dictionary(source, ref) != dictionary(result, ref):
        raise InvalidPDFResult("PDF 구조 트리 또는 역할 매핑이 달라졌습니다.", "pdf_tags")
    for page in source:
        other = result[page.number]
        if (page.xref != other.xref or any(source.xref_get_key(page.xref, key)
                != result.xref_get_key(other.xref, key) for key in ("StructParents", "Contents", "Tabs"))
                or re.findall(rb"/MCID\s*\d+", page.read_contents())
                != re.findall(rb"/MCID\s*\d+", other.read_contents())):
            raise InvalidPDFResult(f"PDF {page.number+1}쪽 태그 연결이 달라졌습니다.", "pdf_tags")


def passive_fields(doc, fields):
    # Standalone text widgets only. Reject field hierarchies, actions,
    # signatures and missing appearance streams instead of flattening them.
    if not re.fullmatch(r"\[(?:\s*\d+ \d+ R)+\s*\]", fields):
        return False
    expected = [int(n) for n in re.findall(r"(\d+) \d+ R", fields)]
    seen = []
    for page in doc:
        for widget in page.widgets():
            ref = widget.xref
            if (widget.field_type != pymupdf.PDF_WIDGET_TYPE_TEXT
                    or doc.xref_get_key(ref, "AP/N")[0] != "xref"
                    or any(doc.xref_get_key(ref, k)[0] != "null" for k in ("A", "AA", "Kids", "Parent", "AF"))):
                return False
            seen.append(ref)
    return sorted(seen) == sorted(expected)


def attachments(doc):
    items = []
    for i in range(doc.embfile_count()):
        meta = doc.embfile_info(i)
        if not 0 <= meta.get("size", -1) <= 64 * 1024 * 1024:
            raise CompressionError("pdf_attachment", "첨부 파일의 크기를 안전하게 검증할 수 없습니다.")
        data = doc.embfile_get(i)
        if len(data) != meta["size"]:
            raise CompressionError("pdf_attachment", "첨부 파일의 길이가 다릅니다.")
        meta.pop("length", None)  # Encoded size changes with Flate.
        items.append((meta, sha256(data).digest()))
    return items
