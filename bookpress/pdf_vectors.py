"""Lossless stream optimization and optional rasterization of isolated path groups."""

from collections import Counter
from hashlib import sha256
from io import BytesIO
import re
import zlib

import pymupdf
from PIL import Image


# PDF names, strings, dictionaries and inline images are not drawing commands.
# Only inspect balanced q ... Q groups and only rasterize numeric path programs.
_SPECIAL = re.compile(rb"%[^\r\n]*|/[^\s()<>\[\]{}/%]*|\(|(?<![^\s<>\[\]()])(BI|BT|ET|q|Q|cm|ri)(?=[\s<>\[\]()/%]|$)")
_STRING = re.compile(rb"\\.|[()]", re.S)
_PATH_OPS = frozenset(b"q Q cm w J j M d i m l c v y h re S s f F f* B B* b b* n W W* G g RG rg K k".split())
_NUMBER = re.compile(rb"[+-]?(?:\d+\.?\d*|\.\d+)")
_MIN_PATH_BYTES = 38000
_MAX_PIXELS = 24_000_000


def references(doc):
    # Include resources outside the visible page tree (hidden content, forms,
    # annotations). A second owner makes changing a mask or path unsafe.
    counts = Counter()
    masks = set()
    for ref in range(1, doc.xref_length()):
        raw = doc.xref_object(ref, compressed=True)
        for match in re.finditer(r"(?<!\d)(\d+) \d+ R\b", raw):
            counts[int(match[1])] += 1
        for match in re.finditer(r"/S?Mask (\d+) \d+ R\b", raw):
            masks.add(int(match[1]))
    return counts, masks


def _groups(raw):
    stack = []
    safe = True
    text = False
    candidates = []
    pos = 0
    while match := _SPECIAL.search(raw, pos):
        pos = match.end()
        token = match[0]
        if token == b"(":
            depth = 1
            for char in _STRING.finditer(raw, pos):
                depth += (char[0] == b"(") - (char[0] == b")")
                if not depth:
                    pos = char.end()
                    break
            if depth:
                return
        elif token == b"BI":
            return
        elif token in (b"cm", b"ri"):
            safe = False
        elif token in (b"BT", b"ET"):
            text = token == b"BT"
        elif token == b"q":
            stack.append((safe, match.start() if safe and not text else None))
            if len(stack) > 64:
                return
        elif token == b"Q":
            if not stack:
                return
            safe, start = stack.pop()
            if start is not None and pos - start >= _MIN_PATH_BYTES:
                candidates.append((start, pos))
    if not stack and not text:
        yield from sorted(candidates)


def _simple_states(doc, page, program):
    # No optional content, transfer functions, non-normal blends or soft masks.
    for name in set(re.findall(rb"/([A-Za-z0-9_]+)\s+gs\b", program)):
        key = "Resources/ExtGState/" + name.decode("ascii")
        kind, value = doc.xref_get_key(page.xref, key)
        if kind != "xref":
            return False
        ref = int(value.split()[0])
        if set(doc.xref_get_keys(ref)) - {"Type", "BM", "CA", "ca", "SMask", "AIS", "OP", "op", "OPM", "SA"}:
            return False
        for k, default in (("BM", "/Normal"), ("SMask", "/None"), ("ca", "1"), ("CA", "1")):
            if doc.xref_get_key(ref, k)[1] not in ("null", default):
                return False
    return True


def _complex(program):
    # Simple line plots and text (including captions) stay scalable/searchable.
    if len(program) > 48 * 1024 * 1024 or len(zlib.compress(program, 1)) < 4500:
        return False
    program = re.sub(rb"/[A-Za-z0-9_]+\s+gs\b", b" ", program)
    if b"/" in program or b"(" in program or b"BT" in program:
        return False
    paths = fills = 0
    for token in re.finditer(rb"[^\s\[\]]+", program):
        op = token[0]
        if op not in _PATH_OPS:
            if not _NUMBER.fullmatch(op):
                return False
        elif op in (b"l", b"c", b"v", b"y", b"re"):
            paths += 1
        elif op in (b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*"):
            fills += 1
    return paths >= 220 and fills > 0


def _picture(doc, page, ref, program):
    # Render just this group in the private candidate, with its actual crop
    # origin, color spaces and graphics resources. Restore even on failure.
    original = doc.xref_stream_raw(ref)
    dictionary = doc.xref_object(ref)
    try:
        doc.update_stream(ref, program, compress=False)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(4, 4), alpha=True, annots=False)
    finally:
        doc.update_stream(ref, original, compress=False)
        doc.update_object(ref, dictionary)
    bounds = Image.frombytes("RGBA", (pix.width, pix.height), pix.samples).getbbox()
    if not bounds:
        return None
    x, y, right, bottom = bounds
    clip = pymupdf.IRect(max(0, x - 2), max(0, y - 2), min(pix.width, right + 2), min(pix.height, bottom + 2))
    crop = pymupdf.Pixmap(pymupdf.csRGB, clip, True)
    crop.copy(pix, clip)
    # MuPDF stores premultiplied color. PNG export unpremultiplies it.
    rgba = Image.open(BytesIO(crop.tobytes("png"))).convert("RGBA")
    alpha = zlib.compress(rgba.getchannel("A").tobytes(), 9)
    rgb = BytesIO()
    rgba.convert("RGB").save(rgb, "JPEG", quality=85, optimize=True, subsampling=0)
    return clip, rgb.getvalue(), alpha


def _image(doc, clip, rgb, alpha):
    def insert(space, codec, data, extra=""):
        ref = doc.get_new_xref()
        doc.update_object(ref, f"<</Type/XObject/Subtype/Image/BitsPerComponent 8/Width {clip.width}"
                          f"/Height {clip.height}/ColorSpace/{space}/Interpolate true {extra}>>")
        doc.update_stream(ref, data, compress=False)
        doc.xref_set_key(ref, "Filter", codec)
        return ref

    mask = insert("DeviceGray", "/FlateDecode", alpha)
    image = insert("DeviceRGB", "/DCTDecode", rgb, f"/SMask {mask} 0 R")
    return image, mask


def _rasterize(doc, page, ref, raw, limit, changes):
    def key(k):
        return doc.xref_get_key(page.xref, k)

    w, h = page.rect.width, page.rect.height
    if (page.rotation or w * h * 16 > _MAX_PIXELS or tuple(page.transformation_matrix)[:4] != (1, 0, 0, -1)
            or key("Resources")[0] not in ("dict", "xref") or key("Group")[0] != "null"
            or key("Resources/XObject")[0] not in ("dict", "null") or doc.get_ocgs()):
        return False
    parts, pictures = [], []
    end = 0
    for a, b in _groups(raw):
        if a < end:
            continue
        program = raw[a:b]
        if not _complex(program) or not _simple_states(doc, page, program):
            continue
        picture = _picture(doc, page, ref, program)
        if not picture:
            continue
        clip, rgb, alpha = picture
        if len(rgb) + len(alpha) + 700 >= len(zlib.compress(program, 9)):
            continue
        name = f"Bookpress{len(pictures)}"
        if key(f"Resources/XObject/{name}")[0] != "null":
            return False
        x, y = pymupdf.Point(clip.x0 / 4, clip.y1 / 4) * ~page.transformation_matrix
        op = f" q {clip.width/4} 0 0 {clip.height/4} {x:.6f} {y:.6f} cm /{name} Do Q ".encode()
        parts.extend((raw[end:a], op))
        pictures.append((name, clip, rgb, alpha))
        end = b
    if not pictures:
        return False
    packed = zlib.compress(b"".join(parts) + raw[end:], 9)
    if len(packed) + sum(len(rgb) + len(alpha) + 700 for _, _, rgb, alpha in pictures) >= limit:
        return False
    # Never mutate an inherited or shared resource dictionary.
    kind, value = key("Resources")
    if kind == "xref":
        doc.xref_set_key(page.xref, "Resources", doc.xref_object(int(value.split()[0]), compressed=True))
    for name, clip, rgb, alpha in pictures:
        image, mask = _image(doc, clip, rgb, alpha)
        doc.xref_set_key(page.xref, "Resources/XObject/" + name, f"{image} 0 R")
        changes.record(doc, image, mask)
    _store(doc, ref, packed)
    changes.record(doc, page.xref, ref)
    changes.vectors[page.number] = (page.xref, ref, len(pictures))
    return True


def _store(doc, ref, packed):
    doc.update_stream(ref, packed, compress=False)
    doc.xref_set_key(ref, "Filter", "/FlateDecode")


def optimize(doc, counts, changes, rasterize, excluded):
    # Identical page drawing programs can share a stream. Each page still
    # resolves its own resources. Never redirect a tagged or shared stream.
    seen = {}
    for page in doc:
        refs = page.get_contents()
        kind, contents = doc.xref_get_key(page.xref, "Contents")
        # Only rewrite direct references to generation-zero streams. An array
        # may contain both shared drawing programs and unique page captions.
        direct = kind in ("xref", "array") and re.findall(r"(\d+) 0 R", contents) == list(map(str, refs))
        for ref in refs:
            if (counts[ref] != 1 or not doc.xref_is_stream(ref)
                    or set(doc.xref_get_keys(ref)) - {"Length", "Filter"}
                    or doc.xref_get_key(ref, "Filter")[1] not in ("null", "/FlateDecode")):
                continue
            original = doc.xref_stream_raw(ref)
            if len(original) < 512:
                continue
            raw = doc.xref_stream(ref)
            if len(raw) < 2048:
                continue
            packed = zlib.compress(raw, 9)
            single = len(refs) == 1 and direct
            if (rasterize and single and page.number not in excluded and len(raw) >= _MIN_PATH_BYTES
                    and _rasterize(doc, page, ref, raw, min(len(original), len(packed)), changes)):
                continue
            if direct and b"MCID" not in raw and doc.xref_get_key(page.xref, "StructParents")[0] == "null":
                digest = sha256(raw).digest()
                existing = seen.get(digest)
                if existing and doc.xref_stream(existing) == raw:
                    contents = re.sub(rf"(?<!\d){ref} 0 R\b", f"{existing} 0 R", contents)
                    doc.xref_set_key(page.xref, "Contents", contents)
                    # Keep object numbering stable. Only the detached copy is emptied.
                    _store(doc, ref, zlib.compress(b""))
                    changes.record(doc, page.xref, ref)
                    changes.reused += 1
                    continue
                seen[digest] = ref
            if len(packed) + 32 < len(original):
                _store(doc, ref, packed)
                changes.record(doc, ref)
                changes.repacked += 1
