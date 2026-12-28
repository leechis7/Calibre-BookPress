"""Build the Calibre ZIP with verified wheels for all supported runtimes."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bookpress import AUTHOR, VERSION, __version__

PLUGIN_FILES = ("plugin-import-name-bookpress.txt", "ui.py", "settings.py", "worker.py", "native.py")
ENGINE_FILES = ("__init__.py", "about.py", "azw3.py", "core.py", "diagnostics.py", "epub.py", "epub_links.py", "images.py",
                "pdf.py", "ebook_pdf.py", "pdf_integrity.py", "pdf_images.py", "pdf_vectors.py", "profiles.py", "settings.py")
PYMUPDF_VERSION = "1.27.2.3"
# SHA-256 values from https://pypi.org/project/PyMuPDF/1.27.2.3/#files
WHEELS = {
    "win32-x86_64": ("win_amd64", "d20f68ef15195e073071dbc4ae7455257c7889af7584e39df490c0a92728526e"),
    "linux-x86_64": ("manylinux_2_28_x86_64", "857842b4888827bd6155a1131341b2822a7ebe9a8c15a975fd7d490d7a64a30c"),
    "linux-arm64": ("manylinux_2_28_aarch64", "1dd460a3ae4597a755f00a3bd9771f5ebf1531dc111f6a36bf05dd00a6b84425"),
    "darwin-arm64": ("macosx_11_0_arm64", "660d93cb6da5bbddf11d3982ae27745dd3a9902d9f24cdb69adab83962294b5a"),
    "darwin-x86_64": ("macosx_10_9_x86_64", "fc1bc3cae6e9e150b0dbb0a9221bdfd411d65f0db2fe359eaa22467d7cc2a05f"),
}


def fetch_wheel(key, target, digest, directory):
    subprocess.run([
        sys.executable, "-m", "pip", "download", "--no-deps", "--only-binary=:all:",
        "--platform", target, "--python-version", "3.10", "--implementation", "cp",
        "--abi", "abi3", "--dest", str(directory), f"PyMuPDF=={PYMUPDF_VERSION}",
    ], check=True)
    wheel = directory / f"pymupdf-{PYMUPDF_VERSION}-cp310-abi3-{target}.whl"
    with wheel.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"Wheel checksum mismatch: {wheel.name}")
    return key, wheel


def main():
    output = ROOT / "dist" / f"Bookpress-Calibre-v{__version__}.zip"
    output.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="bookpress-wheels-") as scratch:
        directory = Path(scratch)
        with ThreadPoolExecutor(max_workers=len(WHEELS)) as pool:
            downloads = [pool.submit(fetch_wheel, key, target, digest, directory)
                         for key, (target, digest) in WHEELS.items()]
            wheels = [download.result() for download in downloads]
        staged = directory / output.name
        with ZipFile(staged, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
            # Calibre can reload the plugin entry point while its old engine modules are still cached.
            entrypoint = (ROOT / "calibre_plugin" / "__init__.py").read_text(encoding="utf-8")
            entrypoint += f"\nBookpressPlugin.author = {AUTHOR!r}\nBookpressPlugin.version = {VERSION!r}\n"
            archive.writestr("__init__.py", entrypoint)
            for filename in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
                archive.write(ROOT / filename, filename)
            for filename in PLUGIN_FILES:
                archive.write(ROOT / "calibre_plugin" / filename, filename)
            for filename in ENGINE_FILES:
                archive.write(ROOT / "bookpress" / filename, f"engine/{filename}")
            for key, wheel in wheels:
                archive.write(wheel, f"wheels/{key}.whl", compress_type=ZIP_STORED)
        shutil.move(staged, output)
    print(output)


if __name__ == "__main__":
    main()
