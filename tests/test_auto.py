import json
import sqlite3
import subprocess
import sys
import unittest
import zlib
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pymupdf

from auto_fixtures import field, tag
from bookpress import ebook_pdf, pdf, pdf_integrity
from bookpress.core import compress
from bookpress.diagnostics import CompressionError, error_event
from bookpress.profiles import DEFAULT_MODE, PROFILES
from scripts.retry_failed import failed_items
from test_compression import make_pdf


class AutomaticCompression(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "original.pdf"
        make_pdf(self.path)

    def test_modes_and_savings(self):
        self.assertEqual(DEFAULT_MODE, "auto")
        self.assertEqual(set(PROFILES), {"auto", "ebook", "recommended", "light", "extreme", "lossless"})
        self.assertEqual(compress(self.path, "light").selected_mode, "light")
        result = compress(self.path, minimum_savings=100)
        self.assertIsNone(result.path)
        self.assertEqual(result.selected_mode, "ebook")
        event = result.event("PDF", "auto")
        self.assertEqual(event["code"], "below_minimum")
        self.assertEqual(event["reduction"], 0)
        self.assertGreater(event["skipped_reduction"], 0)

    def test_retry_from_source_and_select_higher_resolution(self):
        source = self.path.read_bytes()
        render = pdf._ebook_render

        def check(before, after, cover):
            return after.get_images()[0][2] == 160 and render(before, after, cover)

        with patch.object(pdf, "_ebook_render", side_effect=check), \
             patch.object(ebook_pdf, "_save_candidate", wraps=ebook_pdf._save_candidate) as save:
            result = compress(self.path)
        self.assertEqual(result.selected_mode, "recommended")
        self.assertEqual([a["code"] for a in result.attempts], ["pdf_render", "verified"])
        self.assertEqual([call.args[0] for call in save.call_args_list], [self.path] * 2)
        self.assertEqual(source, self.path.read_bytes())

    def test_retry_lossless_then_stop(self):
        with patch.object(pdf, "_ebook_render", return_value=False):
            result = compress(self.path)
        self.assertEqual([a["mode"] for a in result.attempts], ["ebook", "recommended", "lossless"])
        self.assertEqual(result.selected_mode, "lossless")
        with pymupdf.open(result.path) as saved:
            self.assertEqual(saved[0].get_images()[0][2], 640)

    def test_failed_structure_never_published(self):
        source = self.path.read_bytes()
        with patch.object(pdf, "_verify_result", side_effect=pdf.InvalidPDFResult("link", "pdf_links")), \
             self.assertRaises(pdf.InvalidPDFResult) as raised:
            compress(self.path)
        self.assertEqual([a["mode"] for a in raised.exception.attempts], ["ebook", "lossless"])
        self.assertEqual(list(self.root.iterdir()), [self.path])
        self.assertEqual(self.path.read_bytes(), source)

    def test_no_retry_after_timeout_signature_or_encryption(self):
        encrypted = self.root / "encrypted.pdf"
        with pymupdf.open(self.path) as doc:
            doc.save(encrypted, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="reader")
        with patch.object(ebook_pdf, "_save_candidate") as save:
            with patch.object(ebook_pdf, "EBOOK_TIMEOUT", 0), self.assertRaises(TimeoutError):
                compress(self.path)
            with self.assertRaisesRegex(ValueError, "암호화"):
                compress(encrypted)
            with pymupdf.open(self.path) as doc:
                doc.xref_set_key(doc.pdf_catalog(), "Perms", "<<>>")
                doc.saveIncr()
            with self.assertRaisesRegex(ValueError, "서명"):
                compress(self.path)
            save.assert_not_called()

    def test_tag_mutations(self):
        with pymupdf.open(self.path) as source:
            root, parent, item = tag(source)
            for ref, key, value in ((root, "RoleMap", "<<>>"), (parent, "Nums", "[]"),
                                    (item, "Alt", "(other)"), (item, "Pg", f"{root} 0 R"),
                                    (source.pdf_catalog(), "Lang", "(ko)"), (source[0].xref, "StructParents", "1")):
                with self.subTest(key=key), pymupdf.open(stream=source.tobytes()) as result:
                    result.xref_set_key(ref, key, value)
                    with self.assertRaises(pdf.InvalidPDFResult):
                        ebook_pdf._verify_objects(source, result, changed=ebook_pdf.Changes())
            with pymupdf.open(stream=source.tobytes()) as result:
                ref = result[0].get_contents()[-1]
                result.update_stream(ref, result.xref_stream(ref).replace(b"MCID 0", b"MCID 1"))
                with self.assertRaises(pdf.InvalidPDFResult):
                    pdf_integrity.verify_tags(source, result)

    def test_passive_form_and_attachment(self):
        with pymupdf.open(self.path) as doc:
            ref = field(doc)
            doc.embfile_add("notes", b"original")
            doc.saveIncr()
        result = compress(self.path)
        self.assertEqual(result.selected_mode, "lossless")
        with pymupdf.open(result.path) as saved:
            self.assertEqual(saved.embfile_get(0), b"original")
            self.assertEqual(next(saved[0].widgets()).field_value, "Read me")
            saved.embfile_del(0)
            saved.embfile_add("notes", b"modified")
            with pymupdf.open(self.path) as source, self.assertRaises(pdf.InvalidPDFResult):
                ebook_pdf._verify_objects(source, saved, changed=ebook_pdf.Changes(), passive=True)
        with pymupdf.open(self.path) as doc:
            doc.xref_set_key(ref, "AA", "<</K<</S/JavaScript/JS()>>>>")
            doc.saveIncr()
        with patch.object(ebook_pdf, "_save_candidate") as save, self.assertRaises(CompressionError):
            compress(self.path)
        save.assert_not_called()

    def test_stream_equivalence_and_damage(self):
        with pymupdf.open(self.path) as a, pymupdf.open(self.path) as b:
            ref = a[0].get_contents()[0]
            data = a.xref_stream(ref)
            for raw, expected in ((zlib.compress(data), None), (zlib.compress(data + b" "), "pdf_decoded_stream"),
                                  (zlib.compress(data)[:-1], "pdf_filter")):
                b.update_stream(ref, raw, compress=False)
                b.xref_set_key(ref, "Filter", "[/FlateDecode]")
                self.assertEqual(pdf_integrity.difference(a, b, ref, {}), expected)
            b.xref_set_key(ref, "Custom", "1")
            self.assertEqual(pdf_integrity.difference(a, b, ref, {}), "pdf_dictionary")
            b.xref_set_key(ref, "Custom", f"{a.pdf_catalog()} 0 R")
            self.assertEqual(pdf_integrity.difference(a, b, ref, {}), "pdf_reference")

    def test_indirect_stream_length_requires_exact_size_and_preserved_object(self):
        with pymupdf.open(self.path) as a:
            ref = a[0].get_contents()[0]
            length = len(a.xref_stream_raw(ref))
            indirect = a.get_new_xref()
            a.update_object(indirect, str(length))
            a.xref_set_key(ref, "Length", f"{indirect} 0 R")
            with pymupdf.open(stream=a.tobytes()) as b:
                b.xref_set_key(ref, "Length", str(length))
                self.assertIsNone(pdf_integrity.difference(a, b, ref, {}))
                b.update_object(indirect, str(length + 1))
                with self.assertRaises(pdf.InvalidPDFResult):
                    ebook_pdf._verify_objects(a, b, changed=ebook_pdf.Changes())
                self.assertFalse(pdf_integrity._valid_length(b, ("xref", f"{indirect} 0 R"), a.xref_stream_raw(ref)))

    def test_partial_tag_reader_cannot_publish(self):
        with patch.object(pymupdf.TOOLS, "mupdf_warnings", return_value="structure tree broken, assume tree is missing"):
            with self.assertRaises(CompressionError) as caught:
                compress(self.path)
        self.assertEqual(caught.exception.code, "pdf_tags")
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_cli_events(self):
        broken = self.root / "bad.pdf"
        broken.write_bytes(b"broken")
        run = subprocess.run([sys.executable, "-m", "bookpress", "--events", str(self.path),
                              str(broken), "file.mobi"], text=True, capture_output=True)
        self.assertEqual(run.returncode, 1, run.stderr)
        messages = [json.loads(line) for line in run.stdout.splitlines()]
        events = [event for event in messages if "code" in event]
        self.assertEqual([e["code"] for e in events], ["saved", "damaged", "unsupported_format"])
        self.assertEqual(events[0]["requested_mode"], "auto")
        self.assertEqual(events[0]["selected_mode"], "ebook")
        for exc, code in ((TimeoutError(), "timeout"), (RuntimeError(), "worker_error")):
            self.assertEqual(error_event(exc, "PDF", "auto")["code"], code)

    def test_queue_is_read_only_and_finished(self):
        queue = self.root / "queue.db"
        library = self.root / "library"
        library.mkdir()
        size = self.path.stat().st_size
        self.path.rename(library / "original.pdf")
        with closing(sqlite3.connect(library / "metadata.db")) as db:
            db.executescript(f"""
                CREATE TABLE books(id, path);
                CREATE TABLE data(book, format, name, uncompressed_size);
                INSERT INTO books VALUES (1, ''), (2, '');
                INSERT INTO data VALUES (1, 'PDF', 'original', {size}), (2, 'PDF', 'original', {size});
            """)
        with closing(sqlite3.connect(queue)) as db:
            db.executescript(f"""
                CREATE TABLE queue(book, fmt, state, initial_size, updated);
                INSERT INTO queue VALUES (1, 'PDF', 'failed', {size}, '2099-01-01'),
                                         (2, 'PDF', 'failed', 1, '2099-01-01'),
                                         (3, 'PDF', 'working', 0, NULL);
            """)
            with self.assertRaises(ValueError):
                list(failed_items(queue, library))
            db.executescript("UPDATE queue SET state='saved' WHERE book=3;")
        before = queue.read_bytes()
        self.assertEqual(list(failed_items(queue, library)),
                         [(1, "PDF", library.resolve() / "original.pdf"), (2, "PDF", None)])
        self.assertEqual(queue.read_bytes(), before)
