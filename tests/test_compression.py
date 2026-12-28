import io
import tempfile
import unittest
from pathlib import Path
from random import Random
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZIP_STORED, ZipFile

import pymupdf
from PIL import Image

from bookpress import epub, pdf
from bookpress.core import compress


MODES = ("lossless", "light", "recommended", "extreme")
PIXELS = Random(42).randbytes(640 * 24) * 20


def make_pdf(path):
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((20, 40), "Selectable text")
        image = pymupdf.Pixmap(pymupdf.csGRAY, 640, 480, PIXELS, False)
        page.insert_image(pymupdf.Rect(20, 50, 92, 104), pixmap=image)
        doc.set_toc([[1, "Jump", 1]])
        doc.save(path)


def make_epub(path):
    image = io.BytesIO()
    Image.frombytes("L", (640, 480), PIXELS).save(image, "JPEG", quality=99)
    with ZipFile(path, "w") as book:
        book.writestr("mimetype", "application/epub+zip")
        book.writestr("META-INF/container.xml", (
            '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="book.opf"/></rootfiles></container>'
        ))
        book.writestr("book.opf", (
            '<package xmlns="http://www.idpf.org/2007/opf"><manifest>'
            '<item id="p" href="page.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="i" href="scan.jpg" media-type="image/jpeg"/>'
            '</manifest><spine><itemref idref="p"/></spine></package>'
        ))
        book.writestr("page.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml"><body>'
                      + "<p>전자책 본문</p>" * 200 + '<img src="scan.jpg"/></body></html>')
        book.writestr("scan.jpg", image.getvalue())


def make_png_epub(path, *, extra_markup="", dimensions=(640, 480)):
    opaque = io.BytesIO()
    transparent = io.BytesIO()
    existing = io.BytesIO()
    Image.linear_gradient("L").resize(dimensions).save(opaque, "PNG", compress_level=0)
    Image.new("RGBA", (640, 480), (32, 80, 128, 100)).save(transparent, "PNG")
    Image.new("RGB", (16, 16), "red").save(existing, "JPEG")
    with ZipFile(path, "w") as book:
        book.writestr("mimetype", "application/epub+zip")
        book.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="OPS/book.opf"/>'
                                              '</rootfiles></container>')
        book.writestr("OPS/book.opf", (
            '<package xmlns="http://www.idpf.org/2007/opf"><metadata><meta name="cover" content="cover"/></metadata>'
            '<manifest><item id="page" href="Text/page.xhtml" media-type="application/xhtml+xml"/>'
            '<item id="cover" href="Art/%ED%95%9C%20%EA%B8%80.png" media-type="image/png" properties="cover-image"/>'
            '<item id="alpha" href="Art/alpha.png" media-type="image/png"/>'
            '<item id="existing" href="Art/%ED%95%9C%20%EA%B8%80.jpg" media-type="image/jpeg"/>'
            '<item id="css" href="Styles/page.css" media-type="text/css"/>'
            '<item id="svg" href="art.svg" media-type="image/svg+xml"/></manifest>'
            '<spine><itemref idref="page"/></spine><guide>'
            '<reference type="cover" href="Art/%ED%95%9C%20%EA%B8%80.png"/></guide></package>'
        ))
        book.writestr("OPS/Text/page.xhtml", (
            '<html xmlns="http://www.w3.org/1999/xhtml"><head>'
            '<style>img {background: url("../Art/한 글.png")}</style></head>'
            '<body><img src="../Art/%ED%95%9C%20%EA%B8%80.png?size=large&amp;ok=1#photo"/>'
            '<picture><source type="image/png" srcset="../Art/alpha.png 1x, ../Art/%ED%95%9C%20%EA%B8%80.png 2x"/>'
            '<img src="../Art/alpha.png"/></picture>'
            '<div style="background:url(../Art/%ED%95%9C%20%EA%B8%80.png)">전자책 본문</div>'
            f'{extra_markup}</body></html>'
        ))
        book.writestr("OPS/Styles/page.css", (
            '.cover{background-image:URL(../Art/%ED%95%9C%20%EA%B8%80.png)}\n'
            '.label::before{content:"../Art/한 글.png"}\n'
            '.remote{background:url(https://example.com/cover.png)}'
        ))
        book.writestr("OPS/art.svg", (
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
            '<image xlink:href="Art/%ED%95%9C%20%EA%B8%80.png"/></svg>'
        ))
        book.writestr("OPS/Art/한 글.png", opaque.getvalue())
        book.writestr("OPS/Art/alpha.png", transparent.getvalue())
        book.writestr("OPS/Art/한 글.jpg", existing.getvalue())


class CompressionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def check_result(self, source, mode):
        original = source.read_bytes()
        result = compress(source, mode)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(result.before, len(original))
        self.assertIsNotNone(result.path)
        self.assertEqual(result.after, result.path.stat().st_size)
        self.assertLess(result.after, result.before)
        return result.path

    def test_minimum_savings_filters_before_publishing(self):
        source = self.folder / "기준 비교.epub"
        original = b"x" * 1000
        source.write_bytes(original)
        output = self.folder / "결과"
        for size in (901, 900, 899):
            with self.subTest(size=size):
                def candidate(source, destination, mode, progress, *, png_to_jpeg):
                    destination.write_bytes(b"y" * size)

                with patch("bookpress.epub.compress_epub", side_effect=candidate):
                    result = compress(source, output_dir=output, minimum_savings=10)
                if size >= 900:
                    self.assertIsNone(result.path)
                    self.assertEqual(result.after, result.before)
                    self.assertAlmostEqual(result.skipped_reduction, (1000 - size) / 10)
                    self.assertEqual(list(output.iterdir()), [])
                else:
                    self.assertEqual(result.path.stat().st_size, size)
                    self.assertIsNone(result.skipped_reduction)
                self.assertEqual(source.read_bytes(), original)

    def test_pdf_modes(self):
        source = self.folder / "여행 안내.PDF"
        make_pdf(source)
        for mode in MODES:
            with self.subTest(mode=mode), pymupdf.open(self.check_result(source, mode)) as doc:
                self.assertEqual(doc[0].get_text().strip(), "Selectable text")
                self.assertEqual(doc.get_toc(), [[1, "Jump", 1]])
                image = pymupdf.Pixmap(doc, doc[0].get_images()[0][0])
                if mode == "lossless":
                    self.assertEqual(image.samples, PIXELS)
                else:
                    self.assertLess(image.width, 640)

    def test_pdf_keeps_bookmarks_page_boxes_links_and_annotations(self):
        source = self.folder / "PDF 주석과 링크.pdf"
        make_pdf(source)
        with pymupdf.open(source) as book:
            page = book[0]
            page.set_cropbox(pymupdf.Rect(0, 0, 500, 760))
            page.set_rotation(90)
            page.draw_rect(pymupdf.Rect(120, 60, 185, 100), fill=(0.1, 0.5, 0.2))
            page.add_text_annot((130, 120), "읽기 메모")
            page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(20, 28, 100, 44),
                              "uri": "https://example.com/reading"})
            book.set_page_labels([{"startpage": 0, "prefix": "Part-", "style": "D", "firstpagenum": 1}])
            book.saveIncr()
        output = self.check_result(source, "recommended")
        with pymupdf.open(source) as original, pymupdf.open(output) as result:
            first, saved = original[0], result[0]
            self.assertEqual(saved.cropbox, first.cropbox)
            self.assertEqual(saved.rotation, first.rotation)
            self.assertEqual(saved.get_label(), "Part-1")
            self.assertEqual(saved.get_text(), first.get_text())
            self.assertEqual(saved.get_drawings(), first.get_drawings())
            self.assertEqual(result.get_toc(), original.get_toc())
            self.assertEqual(saved.get_links()[0]["uri"], "https://example.com/reading")
            self.assertEqual(next(saved.annots()).info["content"], "읽기 메모")

    def test_pdf_unreadable_scan_or_changed_bookmark_retries_lossless(self):
        source = self.folder / "PDF 원본 유지.pdf"
        make_pdf(source)

        def erase_scan(book, profile):
            xref = book[0].get_images()[0][0]
            book.update_stream(xref, b"\xff" * len(PIXELS))

        def change_bookmark(book, profile):
            book.set_toc([[1, "Different bookmark", 1]])

        for faulty_rewrite in (erase_scan, change_bookmark):
            with self.subTest(fault=faulty_rewrite.__name__):
                with patch.object(pdf, "_rewrite_images", side_effect=faulty_rewrite) as rewrite:
                    result = self.check_result(source, "recommended")
                rewrite.assert_called_once()
                with pymupdf.open(result) as book:
                    self.assertEqual(book.get_toc(), [[1, "Jump", 1]])
                    self.assertEqual(pymupdf.Pixmap(book, book[0].get_images()[0][0]).samples, PIXELS)

    def test_pdf_preserves_books_with_unverified_features(self):
        for name, add_feature in (("레이어", lambda book: book.add_ocg("Layer")),
                                  ("첨부", lambda book: book.embfile_add("notes.txt", b"original attachment"))):
            with self.subTest(feature=name):
                source = self.folder / f"{name}.pdf"
                make_pdf(source)
                with pymupdf.open(source) as book:
                    add_feature(book)
                    book.saveIncr()
                snapshot = source.read_bytes()
                result = compress(source, "extreme")
                self.assertIsNone(result.path)
                self.assertEqual(source.read_bytes(), snapshot)
                self.assertFalse((self.folder / f"{name}_extreme.pdf").exists())

    def test_pdf_does_not_publish_if_lossless_retry_also_fails_validation(self):
        source = self.folder / "PDF 저장안함.pdf"
        make_pdf(source)
        snapshot = source.read_bytes()
        with patch.object(pdf, "_verify_result", side_effect=pdf.InvalidPDFResult("invalid output")) as verify:
            with self.assertRaises(pdf.InvalidPDFResult):
                compress(source, "recommended")
        self.assertEqual(verify.call_count, 2)
        self.assertEqual(list(self.folder.iterdir()), [source])
        self.assertEqual(source.read_bytes(), snapshot)

    def test_epub_modes_default_and_collision(self):
        source = self.folder / "책.epub"
        make_epub(source)
        default = compress(source).path
        snapshot = default.read_bytes()
        with ZipFile(source) as original:
            covers = {}
            for mode in (*MODES, "ebook"):
                with self.subTest(mode=mode):
                    path = self.check_result(source, mode)
                    self.assertNotEqual(path, default)
                    with ZipFile(path) as out:
                        self.assertEqual(out.namelist(), original.namelist())
                        self.assertEqual(out.infolist()[0].compress_type, ZIP_STORED)
                        for name in original.namelist():
                            if mode == "lossless" or name != "scan.jpg":
                                self.assertEqual(out.read(name), original.read(name))
                        covers[mode] = out.read("scan.jpg")
                        with Image.open(io.BytesIO(covers[mode])) as image:
                            image.verify()
            self.assertEqual(len(set(covers.values())), 5)
        self.assertEqual(default.read_bytes(), snapshot)
        with ZipFile(default) as out:
            self.assertEqual(out.read("scan.jpg"), covers["ebook"])
        self.assertEqual(default.name, "책_ebook.epub")
        self.assertIsNone(compress(default, "lossless").path)

    def test_invalid_files_leave_no_output(self):
        for extension in ("pdf", "epub", "txt"):
            with self.subTest(extension=extension):
                path = self.folder / f"broken.{extension}"
                path.write_bytes(b"broken")
                before = set(self.folder.iterdir())
                with self.assertRaises(ValueError):
                    compress(path)
                self.assertEqual(set(self.folder.iterdir()), before)
                self.assertEqual(path.read_bytes(), b"broken")

    def test_epub_default_jpeg_conversion_updates_all_image_references(self):
        source = self.folder / "PNG 책.epub"
        dimensions = (1440, 980)
        make_png_epub(source, dimensions=dimensions)
        path = compress(source).path
        with ZipFile(source) as original, ZipFile(path) as out:
            target = "OPS/Art/한 글-2.jpg"
            structured_path = "%ED%95%9C%20%EA%B8%80-2.jpg"
            self.assertNotIn("OPS/Art/한 글.png", out.namelist())
            self.assertEqual(out.read("OPS/Art/한 글.jpg"), original.read("OPS/Art/한 글.jpg"))
            with Image.open(io.BytesIO(out.read(target))) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertEqual(image.size, dimensions)
                image.verify()
            with Image.open(io.BytesIO(out.read("OPS/Art/alpha.png"))) as image:
                self.assertEqual(image.getpixel((0, 0))[3], 100)
            opf = ElementTree.fromstring(out.read("OPS/book.opf"))
            manifest = opf.find(".//{*}item[@id='cover']")
            self.assertEqual(manifest.get("href"), "Art/" + structured_path)
            self.assertEqual(manifest.get("media-type"), "image/jpeg")
            self.assertEqual(manifest.get("properties"), "cover-image")
            self.assertEqual(opf.find(".//{*}meta[@name='cover']").get("content"), "cover")
            self.assertEqual(opf.find(".//{*}reference").get("href"), "Art/" + structured_path)
            page = ElementTree.fromstring(out.read("OPS/Text/page.xhtml"))
            self.assertEqual(page.find(".//{*}img").get("src"), f"../Art/{structured_path}?size=large&ok=1#photo")
            self.assertIn(structured_path, page.find(".//{*}style").text)
            self.assertIn(structured_path, page.find(".//{*}div").get("style"))
            self.assertEqual(page.find(".//{*}div").text, "전자책 본문")
            sources = page.find(".//{*}source")
            self.assertEqual(sources.get("srcset"), f"../Art/alpha.png 1x, ../Art/{structured_path} 2x")
            self.assertIsNone(sources.get("type"))
            css = out.read("OPS/Styles/page.css").decode()
            self.assertIn(f'url("../Art/{structured_path}")', css)
            self.assertIn('content:"../Art/한 글.png"', css)
            self.assertIn("https://example.com/cover.png", css)
            art = ElementTree.fromstring(out.read("OPS/art.svg"))
            self.assertEqual(art.find(".//{*}image").get("{http://www.w3.org/1999/xlink}href"), "Art/" + structured_path)

    def test_epub_conversion_retains_png_with_opt_out_lossless_or_scripts(self):
        for name, extra, mode, options in (
            ("ebook-opt-out", "", "ebook", {"epub_png_to_jpeg": False}),
            ("opt-out", "", "recommended", {"epub_png_to_jpeg": False}),
            ("lossless", "", "lossless", {}),
            ("scripted", "<script>const cover = '../Art/한 글.png';</script>", "recommended", {}),
        ):
            with self.subTest(name=name):
                source = self.folder / f"{name}.epub"
                make_png_epub(source, extra_markup=extra)
                result = compress(source, mode, **options)
                self.assertIsNotNone(result.path)
                with ZipFile(source) as original, ZipFile(result.path) as out:
                    self.assertIn("OPS/Art/한 글.png", out.namelist())
                    for doc in ("OPS/book.opf", "OPS/Text/page.xhtml", "OPS/art.svg", "OPS/Styles/page.css"):
                        self.assertEqual(out.read(doc), original.read(doc))

    def test_epub_wrong_image_link_or_corrupt_jpeg_retries_with_original_resources(self):
        source = self.folder / "검증.epub"
        make_png_epub(source)
        rewrite_documents = epub.rewrite_documents

        def rewrite_to_wrong_picture(book, entries, media, renamed, references):
            for name, data in rewrite_documents(book, entries, media, renamed, references):
                if renamed and name == "OPS/Text/page.xhtml":
                    # This is a valid URL to a different image already in the book.
                    data = data.replace(b"%ED%95%9C%20%EA%B8%80-2.jpg?size", b"%ED%95%9C%20%EA%B8%80.jpg?size", 1)
                yield name, data

        snapshot = source.read_bytes()
        cases = (
            patch.object(epub, "rewrite_documents", side_effect=rewrite_to_wrong_picture),
            patch.object(epub, "convert_png_to_jpeg", return_value=b"\xff\xd8\xffbroken"),
        )
        for fault in cases:
            with fault as injected:
                result = compress(source)
                injected.assert_called()
            self.assertIsNotNone(result.path)
            self.assertEqual(source.read_bytes(), snapshot)
            with ZipFile(result.path) as out, ZipFile(source) as original:
                self.assertEqual(out.namelist(), original.namelist())
                for name in original.namelist():
                    self.assertEqual(out.read(name), original.read(name))

    def test_epub_falls_back_for_resources_that_may_hide_image_references(self):
        source = self.folder / "호환성.epub"
        make_png_epub(source, extra_markup='<div data-image="../Art/%ED%95%9C%20%EA%B8%80.png"/>')
        for extra_file in (False, True):
            with self.subTest(extra_file=extra_file):
                if extra_file:
                    make_png_epub(source)
                    with ZipFile(source, "a") as book:
                        book.writestr("OPS/unrecognized.widget", "Art/한 글.png")
                result = compress(source)
                self.assertIsNotNone(result.path)
                with ZipFile(result.path) as out, ZipFile(source) as original:
                    self.assertEqual(out.namelist(), original.namelist())
                    for name in original.namelist():
                        self.assertEqual(out.read(name), original.read(name))

    def test_epub_does_not_publish_if_lossless_retry_also_fails_validation(self):
        source = self.folder / "저장안함.epub"
        make_png_epub(source)
        with patch.object(epub, "_verify_archive", side_effect=epub.InvalidOutput("corrupt archive")) as verify:
            with self.assertRaises(epub.InvalidOutput):
                compress(source, "recommended")
        self.assertEqual(verify.call_count, 2)
        self.assertEqual(list(self.folder.iterdir()), [source])
