from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

import pymupdf
from PIL import Image, JpegImagePlugin

from bookpress import ebook_pdf, pdf, pdf_vectors
from bookpress.core import compress
from pdf_fixture import make_vector_pdf


def add_image(page, color, y=10, *, cmyk=False):
    space = pymupdf.csCMYK if cmyk else pymupdf.csRGB
    pix = pymupdf.Pixmap(space, 480, 240, bytes(color) * (480 * 240), False)
    return page.insert_image(pymupdf.Rect(20, y, 92, y + 36), pixmap=pix)


def add_mask(doc, image):
    mask = doc.get_new_xref()
    doc.update_object(mask, "<</Type/XObject/Subtype/Image/Width 480/Height 240/ColorSpace/DeviceGray/BitsPerComponent 8>>")
    doc.update_stream(mask, bytes([0] * 240 + [255] * 240) * 240)
    doc.xref_set_key(image, "SMask", f"{mask} 0 R")
    return mask


class Optimizations(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "input.pdf"

    def test_icc_profile_local_to_image_and_mask(self):
        with pymupdf.open() as doc:
            page = doc.new_page()
            x = add_image(page, (5, 50, 120, 2), cmyk=True)
            mask = add_mask(doc, x)
            doc.save(self.path)
        result = compress(self.path, remove_print_profile=False)
        self.assertIn("CMYK → RGB 1개", result.note)
        with pymupdf.open(result.path) as out:
            self.assertEqual(out.xref_get_key(x, "ColorSpace")[1], "/DeviceRGB")
            self.assertEqual(out.xref_get_key(x, "SMask")[1], f"{mask} 0 R")
            self.assertEqual(out[0].get_images()[0][2:4], (120, 60))
            self.assertEqual(out.xref_get_key(mask, "Width")[1], "120")
            self.assertEqual(out.xref_get_key(mask, "Height")[1], "60")
            self.assertEqual(out.xref_get_key(mask, "Filter")[1], "/FlateDecode")
            alpha = out.xref_stream(mask)
            self.assertEqual(len(alpha), 120 * 60)
            self.assertEqual((alpha[10], alpha[110]), (0, 255))

    def test_unsafe_mask_keeps_the_pair(self):
        for option in ("shared", "Matte", "width", "inverted"):
            with self.subTest(option=option), pymupdf.open() as doc:
                page = doc.new_page()
                x = add_image(page, (90, 100, 110))
                mask = add_mask(doc, x)
                if option == "shared":
                    other = add_image(doc.new_page(), (20, 80, 90))
                    doc.xref_set_key(other, "SMask", f"{mask} 0 R")
                else:
                    key, value = {"Matte": ("Matte", "[1 1 1]"), "width": ("Width", "240"),
                                  "inverted": ("Decode", "[1 0]")}[option]
                    doc.xref_set_key(mask, key, value)
                originals = [ebook_pdf._fingerprint(doc, ref) for ref in [x, mask]]
                edits, _ = ebook_pdf._rewrite(doc, {x: .25}, ebook_pdf.PROFILES["ebook"])
                self.assertFalse(edits.objects)
                self.assertEqual([ebook_pdf._fingerprint(doc, ref) for ref in [x, mask]], originals)

    def test_mask_drawn_elsewhere_is_never_treated_as_a_photo(self):
        with pymupdf.open() as doc:
            page = doc.new_page()
            x = add_image(page, (60, 70, 80))
            mask = add_mask(doc, x)
            doc.new_page().insert_image(pymupdf.Rect(10, 10, 82, 46), xref=mask)
            edits, _ = ebook_pdf._rewrite(doc, {x: .25, mask: .25}, ebook_pdf.PROFILES["ebook"])
            self.assertEqual(edits.objects, {})

    def test_ink_channels_resize_without_an_assumed_profile(self):
        with pymupdf.open() as doc:
            page = doc.new_page()
            x = add_image(page, (22, 48, 93, 11), cmyk=True)
            doc.xref_set_key(x, "ColorSpace", "/DeviceCMYK")
            mask = add_mask(doc, x)
            doc.save(self.path)
        result = compress(self.path)
        with pymupdf.open(result.path) as out:
            self.assertEqual(out.xref_get_key(x, "ColorSpace")[1], "/DeviceCMYK")
            self.assertEqual(out.xref_get_key(mask, "Width")[1], "120")
            ink = pymupdf.Pixmap(out, x).pixel(100, 10)
            for a, b in zip(ink, (22, 48, 93, 11), strict=True):
                self.assertLessEqual(abs(a - b), 2)

    def test_bad_profile_range_or_intent_is_skipped(self):
        for case in ("range", "unknown intent", "damaged"):
            with self.subTest(case=case), pymupdf.open() as doc:
                x = add_image(doc.new_page(), (54, 80, 160, 7), cmyk=True)
                ref = next(i for i in range(1, doc.xref_length()) if doc.xref_get_key(i, "N") == ("int", "4"))
                if case == "damaged":
                    doc.update_stream(ref, b"broken")
                elif case == "range":
                    doc.xref_set_key(ref, "Range", "[0 1 0 1 0 1 0 .9]")
                else:
                    doc.xref_set_key(x, "Intent", "/Unknown")
                edits, _ = ebook_pdf._rewrite(doc, {x: .25}, ebook_pdf.PROFILES["ebook"])
                self.assertFalse(edits.objects)

    def test_lossless_drawing_stream_repack_and_reuse(self):
        raw = b"q 0.2 0.3 0.4 rg\n" + b"".join(
            f"{i%50} {i//50} 1 1 re f\n".encode() for i in range(2000)) + b"Q"
        with pymupdf.open() as doc:
            for _ in range(2):
                page = doc.new_page()
                ref = doc.get_new_xref()
                doc.update_object(ref, "<<>>")
                doc.update_stream(ref, zlib.compress(raw, 1), compress=False)
                doc.xref_set_key(ref, "Filter", "/FlateDecode")
                page.set_contents(ref)
            doc.save(self.path)
        result = compress(self.path)
        self.assertIn("재사용 1개", result.note)
        self.assertIn("재압축", result.note)
        with pymupdf.open(result.path) as out:
            self.assertEqual(out[0].get_contents(), out[1].get_contents())
            self.assertEqual([p.read_contents() for p in out], [raw, raw])

    def test_common_drawing_reused_but_captions_are_kept(self):
        raw = b"q " + b"".join(f"{i%100} {i//100} 1 1 re f ".encode() for i in range(3200)) + b" Q"
        with pymupdf.open() as doc:
            for i in range(2):
                page = doc.new_page()
                page.insert_text((30, 40), f"Caption {i}")
                text = page.get_contents()[0]
                ref = doc.get_new_xref()
                doc.update_object(ref, "<<>>")
                doc.update_stream(ref, raw)
                doc.xref_set_key(page.xref, "Contents", f"[{ref} 0 R {text} 0 R]")
            doc.save(self.path)
        result = compress(self.path)
        self.assertIn("재사용 1개", result.note)
        with pymupdf.open(result.path) as out:
            self.assertEqual(out[0].get_contents()[0], out[1].get_contents()[0])
            self.assertEqual([p.get_text().strip() for p in out], ["Caption 0", "Caption 1"])

    def test_vector_is_opt_in_with_alpha_and_caption(self):
        make_vector_pdf(self.path)
        before = self.path.read_bytes()
        default = compress(self.path)
        small = compress(self.path, rasterize_vectors=True)
        self.assertLess(small.after, default.after)
        with pymupdf.open(default.path or self.path) as old, pymupdf.open(small.path) as new:
            self.assertEqual(old[0].get_images(), [])
            self.assertEqual(new[0].get_text(), old[0].get_text())
            self.assertIn("Searchable caption", new[0].get_text())
            x, mask, width, height, *_ = new[0].get_images()[0]
            self.assertTrue(520 <= width <= 526 and 520 <= height <= 526)
            self.assertEqual(new.xref_get_key(mask, "Filter")[1], "/FlateDecode")
            self.assertEqual(set(new.xref_stream(mask)), {0, 255})
            jpeg = Image.open(BytesIO(new.xref_stream_raw(x)))
            self.assertEqual(JpegImagePlugin.get_sampling(jpeg), 0)
        self.assertEqual(before, self.path.read_bytes())

    def test_unsafe_programs_are_not_selected(self):
        paths = b" ".join(f"{i} {i} l".encode() for i in range(6000))
        self.assertFalse(pdf_vectors._complex(b"q " + paths + b" S Q"))
        for extra in (b"BT (caption) Tj ET", b"/Fig Do", b"/OC /L BDC EMC", b"/Figure <</MCID 2>> BDC EMC"):
            self.assertFalse(pdf_vectors._complex(b"q " + paths + b" f " + extra + b" Q"))
        for prefix in (b"BI ", b"BT ", b"1 0 0 1 20 10 cm ", b"(unclosed "):
            self.assertFalse(list(pdf_vectors._groups(prefix + b"q " + paths + b" f Q")))

    def test_tagged_pdf_keeps_the_structure_tree(self):
        with pymupdf.open() as doc:
            page = doc.new_page()
            add_image(page, (30, 100, 200))
            stream = page.get_contents()[0]
            doc.update_stream(stream, b"/Figure <</MCID 0>> BDC " + page.read_contents() + b" EMC")
            root, item = doc.get_new_xref(), doc.get_new_xref()
            doc.update_object(root, f"<</Type/StructTreeRoot/K [{item} 0 R]/ParentTree<</Nums[0 [{item} 0 R]]>>>>")
            doc.update_object(item, f"<</Type/StructElem/P {root} 0 R/S/Figure/Pg {page.xref} 0 R/K 0>>")
            doc.xref_set_key(page.xref, "StructParents", "0")
            doc.xref_set_key(doc.pdf_catalog(), "StructTreeRoot", f"{root} 0 R")
            doc.save(self.path)
        result = compress(self.path, rasterize_vectors=True)
        with pymupdf.open(result.path) as out, pymupdf.open(self.path) as old:
            for ref in (root, item):
                self.assertEqual(out.xref_object(ref), old.xref_object(ref))
            self.assertEqual(out[0].read_contents(), old[0].read_contents())
            self.assertEqual(out.xref_get_key(out[0].xref, "StructParents")[1], "0")

    def test_restore_only_bad_shared_image_and_mask(self):
        with pymupdf.open() as doc:
            page = doc.new_page()
            bad = add_image(page, (50, 120, 200))
            mask = add_mask(doc, bad)
            good = add_image(page, (230, 85, 90), y=100)
            doc.new_page().insert_image(pymupdf.Rect(10, 10, 82, 46), xref=bad)
            doc.save(self.path)
        render = pdf._ebook_render

        def mismatch(before, after, cover):
            if after.parent.xref_get_key(bad, "Width")[1] != "480":
                return False
            return render(before, after, cover)

        with patch.object(pdf, "_ebook_render", mismatch), patch.object(
                pdf, "_verify_result", wraps=pdf._verify_result) as verify:
            result = compress(self.path)
        self.assertEqual(verify.call_count, 2)
        self.assertIn("이미지 1개", result.note)
        with pymupdf.open(result.path) as out, pymupdf.open(self.path) as old:
            for ref in (bad, mask):
                self.assertEqual(out.xref_stream(ref), old.xref_stream(ref))
                self.assertEqual(out.xref_get_key(ref, "Width")[1], "480")
            self.assertEqual(out.xref_get_key(good, "Width")[1], "120")
        with patch.object(pdf, "_ebook_render", mismatch):
            self.assertIsNone(compress(self.path, minimum_savings=100).path)

    def test_recovery_stops_on_timeout_or_failed_full_recheck(self):
        with pymupdf.open() as doc:
            add_image(doc.new_page(), (0, 16, 32))
            doc.save(self.path)
        before = self.path.read_bytes()
        with patch.object(pdf, "_ebook_render", return_value=False), \
                patch.object(ebook_pdf, "monotonic", side_effect=(0, 121)), self.assertRaises(pdf.RenderFailures):
            compress(self.path, "ebook")
        with patch.object(pdf, "_ebook_render", side_effect=[False, True, False]), \
                self.assertRaises(pdf.RenderFailures):
            compress(self.path, "ebook")
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_vector_fallback_and_no_retry_of_structural_error(self):
        make_vector_pdf(self.path)
        with patch.object(pdf, "_ebook_render", side_effect=lambda a, b, cover: not b.get_images()):
            result = compress(self.path, rasterize_vectors=True)
        with pymupdf.open(result.path or self.path) as out:
            self.assertFalse(out[0].get_images())
        with patch.object(pdf, "_verify_page", side_effect=pdf.InvalidPDFResult("structure")), \
                patch.object(ebook_pdf, "_isolate") as isolate, self.assertRaises(pdf.InvalidPDFResult):
            compress(self.path, rasterize_vectors=True)
        isolate.assert_not_called()
