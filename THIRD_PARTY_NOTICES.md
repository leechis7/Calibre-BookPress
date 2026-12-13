# Licenses and source

Bookpress source is licensed under the GNU Affero General Public License, version 3 only (`AGPL-3.0-only`). See `LICENSE`. The [GitHub releases](https://github.com/leechis7/Calibre-BookPress/releases) provide the source archive for each release tag, including the build scripts and configuration. The README explains how to rebuild the app with your own library builds. The project license does not replace the licenses of the components below.

The standalone archives include the notices supplied by the installed packages and a `BUILD-VERSIONS.txt` file identifying the Python runtime and package versions. The Calibre plugin includes PyMuPDF wheels with their upstream license notices and uses the Python, Qt and Pillow supplied by Calibre itself.

| Component | License | Upstream source for the release build |
|---|---|---|
| PyMuPDF and MuPDF | GNU AGPL 3.0 | [PyMuPDF 1.27.2.3 source distribution](https://pypi.org/project/PyMuPDF/1.27.2.3/#files) and [MuPDF 1.27.2 source release](https://github.com/ArtifexSoftware/mupdf-downloads/releases/tag/1.27.2) |
| PyQt6 | GNU GPL 3.0 | [PyQt6 6.12.1 source distribution](https://pypi.org/project/PyQt6/6.12.1/#files) |
| Qt, from the PyQt6-Qt6 package | GNU LGPL 3.0 with component-specific notices | [Qt 6.12.1 source archive](https://download.qt.io/official_releases/qt/6.12/6.12.1/single/) and [Qt third-party notices](https://doc.qt.io/qt-6/licenses-used-in-qt.html) |
| PyQt6-sip | See the license in the distribution | [PyQt6-sip 13.13.1 source distribution](https://pypi.org/project/PyQt6-sip/13.13.1/#files) |
| Pillow | HPND and bundled library licenses | [Pillow 13.0.0 source distribution](https://pypi.org/project/Pillow/13.0.0/#files) and [Pillow wheel build source](https://github.com/python-pillow/Pillow/tree/13.0.0) |
| PyInstaller bootloader and runtime hooks | GNU GPL with the applicable PyInstaller exception | [PyInstaller 6.22.3 source distribution](https://pypi.org/project/PyInstaller/6.22.3/#files) and [contributed hook sources by version](https://pypi.org/project/pyinstaller-hooks-contrib/#history) |
| CPython | Python Software Foundation License and other included notices | The source archive URL for the exact version is in each standalone archive's `BUILD-VERSIONS.txt` |
