"""Check bundled libraries, worker stdout, and GUI-to-worker communication."""

import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unicodedata import normalize
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QSettings, Qt
from PyQt6.QtWidgets import QApplication, QDialog, QPushButton
from bookpress import AUTHOR, __version__
from bookpress.about import InformationDialog
from bookpress.desktop import APP_ICON, DESKTOP_ID
from bookpress.gui import DefaultsDialog, Window, launch
from pdf_fixture import make_vector_pdf
from test_azw3 import FIXTURE
from test_compression import make_epub, make_pdf


def run_gui(window, app):
    window.start_or_stop()
    deadline = time.monotonic() + 120
    while window.busy and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert not window.busy, "GUI compression timed out"


def check_packaged_icon(executable, folder):
    from PyInstaller.building.icon import normalize_icon_type

    if sys.platform == "win32":
        from PyInstaller.utils.win32.icon import IconFile, RT_GROUP_ICON, RT_ICON
        from PyInstaller.utils.win32.winresource import get_resources

        expected = IconFile(normalize_icon_type(str(APP_ICON), ("ico",), "ico", str(folder)))
        resources = get_resources(str(executable), [RT_ICON, RT_GROUP_ICON])
        images = {data for variants in resources[RT_ICON].values() for data in variants.values()}
        assert resources[RT_GROUP_ICON] and set(expected.images) <= images, "The EXE contains the wrong icon"
    elif sys.platform == "darwin":
        contents = executable.parent.parent
        info = plistlib.loads((contents / "Info.plist").read_bytes())
        embedded = contents / "Resources" / info["CFBundleIconFile"]
        expected = Path(normalize_icon_type(str(APP_ICON), ("icns",), "icns", str(folder)))
        assert embedded.read_bytes() == expected.read_bytes(), "The macOS bundle contains the wrong icon"
    elif sys.platform == "linux":
        data = folder / "데스크톱 데이터"
        subprocess.run([str(executable), "--install-desktop"], timeout=120, check=True,
                       env={**os.environ, "XDG_DATA_HOME": str(data)})
        launcher = data / "applications" / f"{DESKTOP_ID}.desktop"
        fields = launcher.read_text(encoding="utf-8")
        assert "Name=Bookpress" in fields and f"Icon={DESKTOP_ID}" in fields, fields
        icon = data / "icons" / "hicolor" / "512x512" / "apps" / f"{DESKTOP_ID}.png"
        assert icon.read_bytes() == APP_ICON.read_bytes(), "The launcher contains the wrong icon"


def check_information(window):
    assert f"v{__version__}" in window.windowTitle()
    help_button = next(button for button in window.findChildren(QPushButton) if button.text() == "도움말")
    actions = help_button.menu().actions()
    assert [action.text() for action in actions] == ["Bookpress 정보", "개정 이력"]
    opened = []

    def inspect(dialog):
        opened.append((dialog.tabs.currentIndex(), dialog.tabs.widget(0).toPlainText(),
                       dialog.tabs.widget(1).toPlainText()))

    with patch.object(InformationDialog, "exec", inspect):
        for action in actions:
            action.trigger()
    assert [tab for tab, _, _ in opened] == [0, 1]
    for _, about, history in opened:
        assert f"v{__version__}" in about and AUTHOR in about and "독립 앱" in about
        assert f"v{__version__}" in history and "v0.4.0" in history and "v0.2.0" in history


def check_settings(path, target):
    def edit(dialog):
        assert dialog.mode.currentData() == "auto"
        assert dialog.remove_print_profile.isChecked() and dialog.remove_print_profile.isEnabled()
        assert dialog.epub_png_to_jpeg.isEnabled()
        assert dialog.rasterize_vectors.isEnabled() and not dialog.rasterize_vectors.isChecked()
        dialog.rasterize_vectors.setChecked(True)
        dialog.remove_print_profile.setChecked(False)
        dialog.mode.setCurrentIndex(dialog.mode.findData("ebook"))
        next(b for b in dialog.findChildren(QPushButton) if b.text() == "압축 방식 초기화").click()
        if dialog.mode.count() != 6 or dialog.mode.currentData() != "auto":
            raise AssertionError("Reset must select auto among six modes")
        dialog.mode.setCurrentIndex(dialog.mode.findData("light"))
        assert not dialog.remove_print_profile.isEnabled() and not dialog.rasterize_vectors.isEnabled()
        assert dialog.minimum.value() == 10
        dialog.minimum.setValue(23)
        dialog.folder.field.setText(str(target))
        return QDialog.DialogCode.Accepted

    window = Window(QSettings(str(path), QSettings.Format.IniFormat))
    try:
        with patch.object(DefaultsDialog, "exec", edit):
            window.settings_button.click()
        assert window.mode == "light" and window.output_dir == target
        window.modes["ebook"].click()
        assert window.mode == "ebook" and "손실" in window.info.text()
        window.modes["extreme"].click()
        window.reset_folder()
        assert window.mode == "extreme" and window.output_dir is None
    finally:
        window.close()

    restored = Window(QSettings(str(path), QSettings.Format.IniFormat))
    try:
        assert not restored.remove_print_profile and restored.rasterize_vectors
        assert restored.mode == "light" and restored.output_dir == target
        assert restored.minimum_savings == 23 and "23%" in restored.status.text()
    finally:
        restored.close()


def main():
    executable = Path(sys.argv[1]).resolve()
    if not executable.is_file():
        raise SystemExit(f"Executable not found: {executable}")
    reported = subprocess.check_output([str(executable), "--version"], text=True, timeout=120)
    assert reported.strip() == f"Bookpress {__version__}", reported
    app = QApplication([])
    with tempfile.TemporaryDirectory(prefix="bookpress-smoke-") as temporary:
        folder = Path(temporary) / "한글 경로 with spaces"
        folder.mkdir()
        check_packaged_icon(executable, folder)
        pdf, epub, azw3 = folder / "여행 안내.pdf", folder / "전자책.epub", folder / "킨들 책.AZW3"
        make_pdf(pdf)
        make_epub(epub)
        shutil.copyfile(FIXTURE, azw3)
        inputs = (pdf, epub, azw3)
        originals = {path: path.read_bytes() for path in inputs}
        for mode in ("lossless", "light", "recommended", "extreme"):
            result = subprocess.run(
                [str(executable), "--events", "--mode", mode, *map(str, inputs)],
                cwd=temporary, capture_output=True, timeout=120, check=True,
            )
            events = [json.loads(line) for line in result.stdout.splitlines()]
            completed = [event for event in events if "path" in event]
            assert len(completed) == len(inputs), (mode, events, result.stderr)
            assert any("progress" in event for event in events), events
            for source, event in zip(inputs, completed):
                if source == azw3 and mode == "lossless":
                    assert event["path"] is None and event["before"] == event["after"], event
                    continue
                assert event["path"] and Path(event["path"]).is_file(), event
                assert Path(event["path"]).suffix == source.suffix, event
                assert 0 < event["after"] < event["before"], event
        result = subprocess.run(
            [str(executable), "--events", "-o", str(folder / "defaults"), *map(str, inputs)],
            cwd=temporary, capture_output=True, timeout=120, check=True,
        )
        completed = [json.loads(line) for line in result.stdout.splitlines() if b'"path"' in line]
        for event, suffix in zip(completed, ("_ebook", "_ebook", "_recommended"), strict=True):
            output = Path(event["path"])
            assert output.is_file() and output.stem.endswith(suffix), event
            assert event["requested_mode"] == "auto" and event["selected_mode"] == suffix[1:], event
        vector = folder / "벡터.pdf"
        make_vector_pdf(vector)
        result = subprocess.run(
            [str(executable), "--events", "--rasterize-vectors", str(vector)],
            cwd=temporary, capture_output=True, timeout=120, check=True,
        )
        event = json.loads(result.stdout.splitlines()[-1])
        assert event["path"] and "벡터 그림 변환 1개" in event["note"], event
        bad = folder / "broken.pdf"
        bad.write_bytes(b"broken")
        result = subprocess.run(
            [str(executable), "--events", str(bad), str(epub)],
            cwd=temporary, capture_output=True, timeout=120,
        )
        events = [json.loads(line) for line in result.stdout.splitlines()]
        assert result.returncode == 1, result
        assert any("error" in event for event in events), events
        assert any("path" in event for event in events), events
        assert not any("original_copy" in event for event in events), events

        target = folder / "일괄 결과"
        target.mkdir()
        check_settings(folder / "saved.ini", target)
        existing = target / "broken_압축실패-파일오류.pdf"
        existing.write_bytes(b"existing")
        result = subprocess.run(
            [str(executable), "--events", "-m", "lossless", "-o", str(target),
             str(bad), str(azw3), str(epub)],
            cwd=temporary, capture_output=True, timeout=120,
        )
        assert result.returncode == 1, result
        events = [json.loads(line) for line in result.stdout.splitlines()]
        failed, unchanged, compressed = [event for event in events if "progress" not in event]
        assert "error" in failed and unchanged["path"] is None, events
        failed_copy = target / "broken_압축실패-파일오류 (2).pdf"
        unchanged_copy = target / "킨들 책_원본유지-용량감소없음.AZW3"
        assert Path(failed["original_copy"]) == failed_copy, failed
        assert Path(unchanged["original_copy"]) == unchanged_copy, unchanged
        assert failed_copy.read_bytes() == bad.read_bytes() and existing.read_bytes() == b"existing"
        assert unchanged_copy.read_bytes() == originals[azw3]
        assert Path(compressed["path"]) == target / "전자책_lossless.epub", compressed

        # Exercise the real QProcess protocol against the packaged worker.
        # Running with a frozen interpreter must not add '-m bookpress'.
        with patch.object(sys, "frozen", True, create=True), patch.object(
            sys, "executable", str(executable)
        ):
            window = Window(QSettings(str(folder / "default.ini"), QSettings.Format.IniFormat))
            assert window.mode == "auto"
            window.add_files([str(path) for path in inputs])
            try:
                with patch("bookpress.gui.Window", return_value=window), patch.object(app, "exec", return_value=0):
                    launch()
                assert not window.windowIcon().pixmap(32, 32).isNull(), "The window icon is missing"
                check_information(window)
                run_gui(window, app)
                assert window.errors == 0 and window.saved == len(inputs), window.status.text()

                window.clear_books()
                window.preferences.setValue("compression/minimum_savings", 100)
                window.apply_defaults()
                window.add_files([str(epub)])
                window.set_output_folder(str(folder / "절감률 결과"))
                run_gui(window, app)
                assert (window.saved, window.copied, window.errors) == (0, 1, 0), window.status.text()
                row = window.table.topLevelItem(0)
                copy = Path(row.data(0, Qt.ItemDataRole.UserRole))
                assert normalize("NFC", copy.name) == "전자책_원본유지-절감률기준이하.epub", (copy, row.toolTip(3))
                assert copy.read_bytes() == originals[epub]
                assert "기준 100% 이하" in row.toolTip(3)
                only_copy, = copy.parent.iterdir()
                assert only_copy.samefile(copy), (only_copy, copy)

                window.clear_books()
                window.add_files([str(bad), str(azw3)])
                window.output_dir = folder / "GUI 결과"
                window.modes["lossless"].click()
                run_gui(window, app)
                assert (window.saved, window.copied, window.errors) == (0, 2, 1), window.status.text()
                assert not window.open_folder.isHidden()
                for i, source in enumerate((bad, azw3)):
                    row = window.table.topLevelItem(i)
                    copy = Path(row.data(0, Qt.ItemDataRole.UserRole))
                    assert copy.parent.samefile(window.output_dir), (copy, window.output_dir)
                    assert copy.read_bytes() == source.read_bytes(), (copy, source)
                with patch("bookpress.gui.QDesktopServices.openUrl") as open_url:
                    window.open_result(row, 0)
                    assert Path(open_url.call_args.args[0].toLocalFile()).samefile(copy)
                    window.reveal()
                    assert Path(open_url.call_args.args[0].toLocalFile()).samefile(window.output_dir)

                window.clear_books()
                window.add_files([str(azw3)])
                with patch("bookpress.gui.worker_command", return_value=(str(folder / "missing-worker"), [])):
                    run_gui(window, app)
                assert (window.saved, window.copied, window.errors) == (0, 1, 1), window.status.text()
                copy = window.output_dir / "킨들 책_압축실패-엔진오류.AZW3"
                assert copy.read_bytes() == originals[azw3]
            finally:
                window.process.kill()
                window.process.waitForFinished(5000)
                window.busy = False
                window.close()
        for path, original in originals.items():
            assert path.read_bytes() == original, f"Original changed: {path}"
    print("PASS: version, app icons and help menu, packaged PDF/EPUB/AZW3 compression, original copies, collisions, GUI workers")


if __name__ == "__main__":
    main()
