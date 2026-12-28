import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pymupdf

from bookpress import ebook_pdf, pdf, runtime
from bookpress.core import compress
from test_compression import make_pdf


def crash(source, destination, sender, remove_print_profile):
    destination.write_bytes(b"partial")
    os._exit(2)


class EbookPDFTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.source = self.folder / "읽기.pdf"
        make_pdf(self.source)

    def add_features(self):
        with pymupdf.open(self.source) as doc:
            doc.add_ocg("Notes", on=False)
            doc.set_metadata({"title": "Reader", "author": "Bookpress"})
            doc.set_page_labels([{"startpage": 0, "prefix": "A-", "style": "D"}])
            page = doc[0]
            page.add_text_annot((25, 170), "note")
            page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(50, 50, 100, 80),
                              "uri": "https://example.com"})
            doc.xref_set_key(doc.pdf_catalog(), "AcroForm", "<</Fields[]>>")
            doc.xref_set_key(doc.pdf_catalog(), "OpenAction", f"<</S/GoTo/D[{page.xref} 0 R/Fit]>>")
            doc.new_page().insert_text((20, 40), "Second page", fontsize=7)
            doc.saveIncr()

    def add_print_profile(self, *, shared=False, intent="GTS_PDFX"):
        # Obtain a real CMYK profile from the engine without shipping an external fixture.
        with pymupdf.open() as sample:
            pixels = pymupdf.Pixmap(pymupdf.csCMYK, 4, 4, bytes(64), False)
            sample.new_page().insert_image(pymupdf.Rect(0, 0, 4, 4), pixmap=pixels)
            data = next(sample.xref_stream(x) for x in range(1, sample.xref_length())
                        if sample.xref_get_key(x, "N") == ("int", "4"))
        with pymupdf.open(self.source) as doc:
            profile, output = doc.get_new_xref(), doc.get_new_xref()
            doc.update_object(profile, "<</N 4>>")
            doc.update_stream(profile, data)
            doc.update_object(output, f"<</Type/OutputIntent/S/{intent}/DestOutputProfile {profile} 0 R>>")
            doc.xref_set_key(doc.pdf_catalog(), "OutputIntents", f"[{output} 0 R]")
            if shared:
                doc.xref_set_key(doc.pdf_catalog(), "SharedProfile", f"{profile} 0 R")
            doc.saveIncr()
        return profile

    def test_print_profile_default_removal_and_opt_out(self):
        profile = self.add_print_profile()
        before = self.source.read_bytes()
        removed = compress(self.source, "ebook", ebook_worker=runtime.run_ebook_worker)
        retained = compress(self.source, "ebook", remove_print_profile=False, ebook_worker=runtime.run_ebook_worker)
        self.assertIn("제거", removed.note)
        self.assertIn("유지", retained.note)
        self.assertLess(removed.after, retained.after)
        with pymupdf.open(removed.path) as small, pymupdf.open(retained.path) as full:
            self.assertEqual(small.xref_get_key(small.pdf_catalog(), "OutputIntents")[0], "null")
            self.assertFalse(small.xref_is_stream(profile))
            self.assertTrue(full.xref_is_stream(profile))
            self.assertEqual(small[0].get_text(), full[0].get_text())
        self.assertEqual(self.source.read_bytes(), before)

    def test_profile_removal_retries_only_with_full_verification(self):
        profile = self.add_print_profile()
        with patch.object(pdf, "_same_render", side_effect=[False, True, True]):
            result = compress(self.source, "ebook")
        self.assertIn("검증 미통과", result.note)
        with pymupdf.open(result.path) as saved:
            self.assertTrue(saved.xref_is_stream(profile))
        with patch.object(pdf, "_same_render", return_value=False), self.assertRaises(pdf.InvalidPDFResult):
            compress(self.source, "ebook")
        self.assertEqual(set(self.folder.iterdir()), {self.source, result.path})

    def test_shared_and_archival_profiles_are_preserved(self):
        for options in ({"shared": True}, {"intent": "GTS_PDFA1"}):
            with self.subTest(options=options):
                profile = self.add_print_profile(**options)
                result = compress(self.source, "ebook")
                self.assertIn("유지", result.note)
                with pymupdf.open(result.path) as saved:
                    self.assertTrue(saved.xref_is_stream(profile))

    def test_ebook_preserves_structure_and_checks_every_page(self):
        self.add_features()
        self.assertIsNone(compress(self.source, "recommended").path)
        with patch.object(pdf, "_same_render", wraps=pdf._same_render) as render:
            result = compress(self.source, "ebook")
        self.assertEqual(sum(call.kwargs.get("high_resolution", False) for call in render.call_args_list), 2)
        with pymupdf.open(self.source) as before, pymupdf.open(result.path) as after:
            self.assertEqual(before.get_ocgs(), after.get_ocgs())
            self.assertEqual(before.get_layer(), after.get_layer())
            self.assertEqual(before.metadata, after.metadata)
            for key in ("AcroForm", "OpenAction"):
                self.assertEqual(before.xref_get_key(before.pdf_catalog(), key),
                                 after.xref_get_key(after.pdf_catalog(), key))
            self.assertEqual(after[0].get_label(), "A-1")
            self.assertEqual(after[0].get_links()[0]["uri"], "https://example.com")
            self.assertEqual(after[1].get_text().strip(), "Second page")
            self.assertEqual(after[0].get_images()[0][2], 120)
        self.assertIsNone(compress(result.path, "ebook", minimum_savings=100).path)

    def test_shared_cmyk_image_keeps_ink_levels_and_largest_placement(self):
        source = self.folder / "CMYK.pdf"
        ink = (20, 90, 170, 10)
        with pymupdf.open() as doc:
            page = doc.new_page()
            pixmap = pymupdf.Pixmap(pymupdf.csCMYK, 480, 240, bytes(ink) * 480 * 240, False)
            xref = page.insert_image(pymupdf.Rect(20, 20, 92, 56), pixmap=pixmap)
            doc.xref_set_key(xref, "ColorSpace", "/DeviceCMYK")
            page.insert_image(pymupdf.Rect(20, 150, 164, 222), xref=xref)
            doc.save(source)
        with pymupdf.open(compress(source, "ebook").path) as result:
            image = pymupdf.Pixmap(result, xref)
            self.assertEqual((image.width, image.height), (240, 120))
            for before, after in zip(ink, image.pixel(0, 0), strict=True):
                self.assertLessEqual(abs(before - after), 2)

    def test_rejects_forms_actions_signatures_and_encryption(self):
        def field(doc):
            widget = pymupdf.Widget()
            widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
            widget.field_name = "input"
            widget.rect = pymupdf.Rect(100, 100, 200, 120)
            doc[0].add_widget(widget)

        for feature, reason in ((field, "양식"), (lambda d: d.xref_set_key(d.pdf_catalog(), "OpenAction",
                                  "<</S/JavaScript/JS()>>"), "열기"),
                                (lambda d: d.xref_set_key(d.pdf_catalog(), "Perms", "<<>>"), "서명")):
            with self.subTest(reason=reason), pymupdf.open(self.source) as doc:
                feature(doc)
                with self.assertRaisesRegex(ValueError, reason):
                    ebook_pdf._check_features(doc)
        encrypted = self.folder / "protected.pdf"
        with pymupdf.open(self.source) as doc:
            doc.save(encrypted, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="reader")
        with self.assertRaisesRegex(ValueError, "암호화"):
            compress(encrypted, "ebook")

    def test_changed_hidden_object_or_render_never_published(self):
        self.add_features()
        original = self.source.read_bytes()
        rewrite = ebook_pdf._rewrite

        def damaged(doc, scales, profile):
            changes = rewrite(doc, scales, profile)
            doc.xref_set_key(doc.pdf_catalog(), "OpenAction", "null")
            return changes

        with patch.object(ebook_pdf, "_rewrite", damaged), self.assertRaises(pdf.InvalidPDFResult):
            compress(self.source, "ebook")
        with patch.object(pdf, "_same_render", side_effect=lambda *a, **kw: not kw.get("high_resolution")), self.assertRaises(pdf.InvalidPDFResult):
            compress(self.source, "ebook")
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(list(self.folder.iterdir()), [self.source])

    def test_only_cover_allows_moderate_local_color_shift(self):
        def book(color, side=128):
            doc = pymupdf.open()
            self.addCleanup(doc.close)
            samples = bytes(color) * (side * side // 8) + bytes((100, 100, 100)) * (side * side * 7 // 8)
            image = pymupdf.Pixmap(pymupdf.csRGB, side, side, samples, False)
            for _ in range(2):
                doc.new_page(width=128, height=128).insert_image(pymupdf.Rect(0, 0, side, side), pixmap=image)
            return doc

        original = book((100, 100, 100))
        color = book((100, 100, 140))
        self.assertTrue(pdf._looks_like_cover(original[0]))
        self.assertFalse(pdf._looks_like_cover(original[1]))
        self.assertFalse(pdf._looks_like_cover(book((100, 100, 100), 32)[0]))
        for high in (False, True):
            self.assertTrue(pdf._same_render(original[0], color[0], True, high_resolution=high, cover=True))
            self.assertFalse(pdf._same_render(original[0], color[0], True, high_resolution=high))
            for changed in ((140, 140, 140), (100, 100, 165), (255, 255, 255)):
                self.assertFalse(pdf._same_render(original[0], book(changed)[0], True,
                                                  high_resolution=high, cover=True))

    def test_default_pdf_mode(self):
        text = self.folder / "text.pdf"
        with pymupdf.open() as doc:
            doc.new_page().insert_text((20, 40), "Selectable text")
            doc.save(text)
        default = compress(self.source)
        self.assertEqual(default.path.name, "읽기_ebook.pdf")
        with pymupdf.open(default.path) as book:
            self.assertEqual(book[0].get_images()[0][2], 120)
        result = compress(text)
        with pymupdf.open(result.path or text) as doc:
            self.assertEqual(doc[0].get_text().strip(), "Selectable text")

    def test_worker_failure_and_minimum_savings(self):
        original = self.source.read_bytes()
        with patch.object(runtime, "_ebook_job", crash), self.assertRaisesRegex(RuntimeError, "중단"):
            compress(self.source, "ebook", ebook_worker=runtime.run_ebook_worker)
        with patch.object(runtime, "EBOOK_TIMEOUT", 0), self.assertRaises(TimeoutError):
            compress(self.source, "ebook", ebook_worker=runtime.run_ebook_worker)
        result = compress(self.source, "ebook", minimum_savings=100, ebook_worker=runtime.run_ebook_worker)
        self.assertIsNone(result.path)
        self.assertGreater(result.skipped_reduction, 0)
        self.assertEqual(list(self.folder.iterdir()), [self.source])
        self.assertEqual(self.source.read_bytes(), original)
