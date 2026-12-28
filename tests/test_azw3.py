import io
import tempfile
import unittest
from pathlib import Path
from struct import iter_unpack, pack, pack_into, unpack_from

from PIL import Image

from bookpress.core import compress


# Generated from a two-chapter HTML sample and two geometric drawings with ebook-convert.
FIXTURE = Path(__file__).with_name("fixtures") / "bookpress.azw3"
ILLUSTRATION = 16


def unpack_book(data):
    count = unpack_from(">H", data, 76)[0]
    entries = list(iter_unpack(">I4s", data[78:78 + 8 * count]))
    offsets, identities = zip(*entries)
    records = [data[start:end] for start, end in zip(offsets, (*offsets[1:], len(data)))]
    return offsets, identities, records


class Azw3Tests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.source = self.folder / "한글 책.AZW3"
        self.original = FIXTURE.read_bytes()
        self.offsets, self.identities, self.records = unpack_book(self.original)

    def test_default_uses_recommended_settings(self):
        self.source.write_bytes(self.original)
        result = compress(self.source)
        self.assertEqual(result.path.name, "한글 책_recommended.AZW3")
        self.assertEqual(result.path.read_bytes(), compress(self.source, "recommended").path.read_bytes())

    def test_lossy_modes_preserve_all_other_records(self):
        self.source.write_bytes(self.original)
        for mode in ("light", "recommended", "extreme"):
            with self.subTest(mode=mode):
                progress = []
                result = compress(self.source, mode, progress=lambda done, total: progress.append((done, total)))
                self.assertIsNotNone(result.path)
                self.assertEqual(result.path.suffix, ".AZW3")
                self.assertLess(result.after, result.before)
                offsets, identities, records = unpack_book(result.path.read_bytes())
                self.assertEqual(identities, self.identities)
                self.assertEqual(offsets[ILLUSTRATION], self.offsets[ILLUSTRATION])
                self.assertLess(offsets[ILLUSTRATION + 1], self.offsets[ILLUSTRATION + 1])
                self.assertEqual(records[:ILLUSTRATION], self.records[:ILLUSTRATION])
                self.assertEqual(records[ILLUSTRATION + 1:], self.records[ILLUSTRATION + 1:])
                with Image.open(io.BytesIO(records[ILLUSTRATION])) as image:
                    self.assertEqual(image.format, "JPEG")
                    self.assertEqual(max(image.size), 1280 if mode == "extreme" else 1600)
                    image.verify()
                self.assertEqual(progress[0], (0, len(records)))
                self.assertEqual(progress[-1], (len(records), len(records)))
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_lossless_keeps_the_original_without_a_copy(self):
        self.source.write_bytes(self.original)
        result = compress(self.source, "lossless")
        self.assertIsNone(result.path)
        self.assertEqual(result.before, result.after)
        self.assertEqual(list(self.folder.iterdir()), [self.source])
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_fixed_layout_keeps_image_dimensions(self):
        data = bytearray(self.original)
        flag = data.index(pack(">II4s", 528, 12, b"true"), self.offsets[0], self.offsets[1])
        pack_into(">I", data, flag, 122)  # Change the fixture's flag to EXTH fixed-layout.
        self.source.write_bytes(data)
        result = compress(self.source, "extreme")
        self.assertIsNotNone(result.path)
        _, _, records = unpack_book(result.path.read_bytes())
        with Image.open(io.BytesIO(records[ILLUSTRATION])) as image:
            self.assertEqual(image.size, (1600, 1080))

    def test_png_with_record_padding_stays_png(self):
        image_data = io.BytesIO()
        Image.new("RGB", (1600, 1080), "navy").save(image_data, "PNG")
        png = image_data.getvalue() + b"\x00" * 2
        start, end = self.offsets[ILLUSTRATION:ILLUSTRATION + 2]
        data = bytearray(self.original[:start] + png + self.original[end:])
        for index in range(ILLUSTRATION + 1, len(self.offsets)):
            pack_into(">I", data, 78 + 8 * index, self.offsets[index] + len(png) - (end - start))
        self.source.write_bytes(data)
        result = compress(self.source, "extreme")
        self.assertIsNotNone(result.path)
        _, _, records = unpack_book(result.path.read_bytes())
        self.assertTrue(records[ILLUSTRATION].endswith(b"\x00\x00"))
        with Image.open(io.BytesIO(records[ILLUSTRATION])) as image:
            self.assertEqual(image.format, "PNG")
            self.assertEqual(image.width, 1280)
            image.verify()

    def test_drm_and_invalid_structure_publish_nothing(self):
        record_zero = self.offsets[0]
        exth = record_zero + 16 + unpack_from(">I", self.original, record_zero + 20)[0]
        for offset, encoded, message in (
            (record_zero + 12, pack(">H", 2), "DRM"),
            (record_zero + 36, pack(">I", 6), "KF8"),
            (78 + 8, pack(">I", self.offsets[0] - 1), "손상"),
            (exth + 4, pack(">I", 0xFFFFFFFF), "손상"),
        ):
            with self.subTest(offset=offset):
                data = self.original[:offset] + encoded + self.original[offset + len(encoded):]
                self.source.write_bytes(data)
                with self.assertRaisesRegex(ValueError, message):
                    compress(self.source)
                self.assertEqual(list(self.folder.iterdir()), [self.source])
                self.assertEqual(self.source.read_bytes(), data)
