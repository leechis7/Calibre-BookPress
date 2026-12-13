"""Resolve and update internal image URLs before renaming EPUB resources."""

import posixpath
import re
from urllib.parse import quote, unquote, urlsplit, urlunsplit
from xml.dom.minidom import parseString
from xml.parsers.expat import ExpatError


_XML_EXTENSIONS = {".opf", ".xml", ".xhtml", ".xht", ".html", ".htm", ".svg", ".ncx", ".smil", ".smi"}
_XML_TYPES = {"text/html", "text/xml", "application/xml", "application/smil"}
_URL_ATTRIBUTES = {"href", "src", "poster", "data", "background", "longdesc", "cite", "uri", "full-path"}
_SVG_STYLE_ATTRIBUTES = {"fill", "stroke", "filter", "clip-path", "mask", "cursor", "marker-start",
                         "marker-mid", "marker-end", "color-profile"}
_SCRIPT_TYPES = {"application/javascript", "text/javascript", "application/ecmascript", "text/ecmascript"}
_PASSIVE_EXTENSIONS = {".avif", ".bmp", ".gif", ".jpg", ".jpeg", ".png", ".webp", ".ico",
                       ".otf", ".ttf", ".woff", ".woff2", ".m4a", ".mp3", ".mp4", ".ogg", ".wav", ".webm"}
_PASSIVE_TYPES = {"image/avif", "image/bmp", "image/gif", "image/jpeg", "image/png", "image/webp",
                 "font/otf", "font/ttf", "font/woff", "font/woff2", "application/vnd.ms-opentype",
                 "application/font-sfnt", "application/font-woff", "application/font-woff2",
                 "audio/aac", "audio/mp4", "audio/mpeg", "audio/ogg", "audio/wav", "video/mp4", "video/webm"}
_MAX_DOCUMENT_BYTES = 4 * 1024 * 1024
_XML_NS = "http://www.w3.org/XML/1998/namespace"
_CSS_STRING = r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\''
_CSS_TOKEN = re.compile(
    r"/\*.*?\*/"
    rf"|(?<![\w-])url\(\s*(?P<url>{_CSS_STRING}|[^\s()'\"\\]*)\s*\)"
    rf"|{_CSS_STRING}"
    r"|(?P<unsupported>\\|/\*|['\"]|(?<![\w-])(?:url|image|(?:-webkit-)?image-set)\s*\("
    r"|\[\s*(?:[\w-]*\|)?(?:src|href|srcset|poster|data)\s*[*~|^$]?=)",
    re.IGNORECASE | re.DOTALL,
)
_SRCSET_URL = re.compile(r"[^ \t\r\n\f]+")
_SRCSET_SEPARATORS = re.compile(r"[, \t\r\n\f]*")


class UnsupportedReferences(ValueError):
    """An EPUB's references cannot all be rewritten safely."""


def _read_document(book, name):
    if book.getinfo(name).file_size > _MAX_DOCUMENT_BYTES:
        raise UnsupportedReferences("Large reference document")
    return book.read(name)


def _resolve(document, value):
    value = value.strip()
    if not value or value.startswith("//"):
        return None, None
    parts = urlsplit(value)
    if parts.scheme or parts.netloc or not parts.path:
        return None, None
    decoded = unquote(parts.path, errors="strict")
    if "\\" in decoded or "\0" in decoded:
        raise UnsupportedReferences("Ambiguous publication URL")
    directory = posixpath.dirname("/" + document)
    target = posixpath.normpath(posixpath.join(directory, decoded)).lstrip("/")
    return parts, target


def _renamed_url(document, value, parts, target, renamed):
    if target not in renamed:
        return value
    updated = renamed[target]
    if parts.path.startswith("/"):
        path = "/" + updated
    else:
        path = posixpath.relpath("/" + updated, posixpath.dirname("/" + document))
    return urlunsplit(("", "", quote(path, safe="/"), parts.query, parts.fragment))


def _markup_elements(document):
    for element in document.getElementsByTagName("*"):
        if (element.hasAttributeNS(_XML_NS, "base") or element.localName == "script"
                or (element.localName == "base" and element.hasAttribute("href"))
                or (element.localName in {"animate", "set"}
                    and element.getAttribute("attributeName").rsplit(":", 1)[-1] in {"href", "src"})):
            raise UnsupportedReferences("Dynamic or nonstandard URL base")
        yield element


def _manifest_item(element):
    return element.localName == "item" and getattr(element.parentNode, "localName", None) == "manifest"


def publication_media(book, packages):
    """Return the media types declared for each local publication resource."""
    media = {name: {"application/oebps-package+xml"} for name in packages}
    try:
        for name in packages:
            with parseString(_read_document(book, name)) as document:
                for element in _markup_elements(document):
                    if not _manifest_item(element):
                        continue
                    kind = element.getAttribute("media-type").strip().lower()
                    if kind in _SCRIPT_TYPES or "scripted" in element.getAttribute("properties").split():
                        raise UnsupportedReferences("Scripted publication")
                    _, target = _resolve(name, element.getAttribute("href"))
                    if target is not None:
                        media.setdefault(target, set()).add(kind)
    except (ExpatError, ValueError, RecursionError) as exc:
        raise UnsupportedReferences("Unrecognized manifest references") from exc
    return media


def _rewrite_css(text, rewrite):
    def replace(token):
        if token.group("unsupported") is not None:
            raise UnsupportedReferences("Unsupported CSS URL syntax")
        value = token.group("url")
        if value is None:
            return token[0]
        if value.startswith(("'", '"')):
            value = value[1:-1]
        if "\\" in value:
            raise UnsupportedReferences("Escaped CSS URL")
        target = rewrite(value)
        if target == value:
            return token[0]
        target = target.replace("\\", "\\\\").replace('"', '\\"')
        return f'url("{target}")'

    return _CSS_TOKEN.sub(replace, text)


def _rewrite_srcset(text, rewrite):
    """Apply the URL-token boundaries used by HTML srcset, including data URLs."""
    position = changed_count = count = 0
    edits = []
    while position < len(text):
        start = _SRCSET_SEPARATORS.match(text, position).end()
        match = _SRCSET_URL.match(text, start)
        if match is None:
            break
        original = match[0].rstrip(",")
        updated = rewrite(original)
        count += 1
        if original != updated:
            edits.extend((text[position:start], updated))
            changed_count += 1
        else:
            edits.append(text[position:start + len(original)])
        next_position = match.end()
        if len(original) == len(match[0]):
            comma = text.find(",", next_position)
            next_position = len(text) if comma < 0 else comma + 1
            if "(" in text[match.end():next_position]:
                raise UnsupportedReferences("Unsupported srcset descriptors")
        edits.append(text[start + len(original):next_position])
        position = next_position
    edits.append(text[position:])
    return "".join(edits), changed_count, count


def _rewrite_markup(data, rewrite, is_renamed):
    with parseString(data) as document:
        changed = False
        for element in _markup_elements(document):
            direct_image = False
            srcset_changed = srcset_count = 0
            for attribute in list(element.attributes.values()):
                name, previous = attribute.localName, attribute.value
                if name == "srcdoc" or name.startswith("on") or previous.lstrip().lower().startswith("javascript:"):
                    raise UnsupportedReferences("Scripted publication")
                if name in _URL_ATTRIBUTES:
                    updated = rewrite(previous)
                    if updated != previous and name in {"href", "src", "data"}:
                        direct_image = True
                elif name == "srcset":
                    updated, srcset_changed, srcset_count = _rewrite_srcset(previous, rewrite)
                elif name == "style" or name in _SVG_STYLE_ATTRIBUTES:
                    updated = _rewrite_css(previous, rewrite)
                else:
                    if is_renamed(previous):
                        raise UnsupportedReferences("Image URL in an unsupported attribute")
                    continue
                if updated != previous:
                    attribute.value = updated
                    changed = True
            if _manifest_item(element) and direct_image:
                element.setAttribute("media-type", "image/jpeg")
            if element.getAttribute("type").strip().lower() == "image/png":
                if srcset_changed and srcset_changed != srcset_count:
                    element.removeAttribute("type")
                elif srcset_changed or (direct_image and not srcset_count):
                    element.setAttribute("type", "image/jpeg")
            if element.localName == "style":
                nodes = [node for node in element.childNodes if node.nodeType in {node.TEXT_NODE, node.CDATA_SECTION_NODE}]
                old_style = "".join(node.data for node in nodes)
                new_style = _rewrite_css(old_style, rewrite)
                if old_style != new_style:
                    nodes[0].data = new_style
                    for node in nodes[1:]:
                        node.data = ""
                    changed = True
        return document.toxml(encoding="utf-8") if changed else None


def rewrite_documents(book, entries, media, renamed, references):
    """Yield updated documents. If a reference is ambiguous, discard the conversion plan."""
    try:
        for info in entries:
            name = info.filename
            if info.is_dir() or name == "mimetype":
                continue
            extension = posixpath.splitext(name)[1].lower()
            kinds = media.get(name, set())
            if extension in {".js", ".mjs"} or kinds & _SCRIPT_TYPES:
                raise UnsupportedReferences("Scripted publication")

            def rewrite(value):
                parts, target = _resolve(name, value)
                if target is not None:
                    references[name, renamed.get(target, target), parts.query, parts.fragment] += 1
                return _renamed_url(name, value, parts, target, renamed)

            def is_renamed(value):
                return bool(renamed) and _resolve(name, value)[1] in renamed

            if extension == ".css" or "text/css" in kinds:
                original = _read_document(book, name).decode("utf-8")
                updated = _rewrite_css(original, rewrite)
                if original != updated:
                    yield name, updated.encode("utf-8")
            elif (extension in _XML_EXTENSIONS or kinds & _XML_TYPES
                  or any(kind.endswith("+xml") for kind in kinds)):
                updated = _rewrite_markup(_read_document(book, name), rewrite, is_renamed)
                if updated is not None:
                    yield name, updated
            elif not (kinds and kinds <= _PASSIVE_TYPES or not kinds and extension in _PASSIVE_EXTENSIONS):
                raise UnsupportedReferences("Unrecognized publication resource")
    except (ExpatError, ValueError, RecursionError) as exc:
        raise UnsupportedReferences("Unrecognized publication references") from exc
