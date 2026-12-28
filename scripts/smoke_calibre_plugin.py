"""Run with calibre-debug after installing the plugin into an isolated config."""

from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import platform
from queue import Queue
from random import Random
from struct import pack_into, unpack_from
import sys
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZipFile

from calibre.customize.ui import initialized_plugins
from calibre.db.backend import DB
from calibre.db.cache import Cache
from calibre.ebooks.metadata.book.base import Metadata
from calibre.gui2 import gprefs
from calibre.gui2.ui import Main
from qt.core import QApplication, QDialog, QMainWindow, QModelIndex


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def check_azw3(path):
    # Calibre is a reader for this integration check. Bookpress only edits image records.
    from calibre.ebooks.oeb.polish.container import get_container
    from calibre.ebooks.oeb.polish.toc import get_toc

    book = get_container(str(path), tweak_mode=True)
    text = "".join("".join(book.parsed(name).itertext()) for name, _ in book.spine_names)
    check("한글 본문 확인" in text and "Second chapter text." in text, "The AZW3 text changed")
    titles = {entry.title for entry in get_toc(book).iterdescendants()}
    check({"First chapter", "Second chapter"} <= titles, "The AZW3 table of contents changed")


def check_information(action, plugin):
    from calibre_plugins.bookpress.engine.about import InformationDialog

    actions = [item for item in action.qaction.menu().actions() if not item.isSeparator()]
    info_actions = actions[-2:]
    check([item.text() for item in info_actions] == ["Bookpress 정보", "개정 이력"],
          "Missing items in the toolbar menu")
    opened = []

    def inspect(dialog):
        opened.append((dialog.tabs.currentIndex(), dialog.tabs.widget(0).toPlainText(),
                       dialog.tabs.widget(1).toPlainText()))

    with patch.object(InformationDialog, "exec", inspect):
        for item in info_actions:
            item.trigger()
    check([tab for tab, _, _ in opened] == [0, 1], "The information actions opened the wrong tabs")
    version = "v" + ".".join(map(str, plugin.version))
    for _, about, history in opened:
        check(version in about and plugin.author in about and "Calibre 플러그인" in about, "Wrong plugin information")
        check(version in history and "v0.4.0" in history and "v0.2.0" in history, "Missing release history")


def make_pdf(path):
    # A valid uncompressed PDF fixture without importing the PDF engine.
    stream = b"BT /F1 12 Tf 20 40 Td (Readable text) Tj ET\nq 72 0 0 54 20 80 cm /Im1 Do Q\n"
    pixels = Random(42).randbytes(640 * 24) * 20
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] "
        b"/Resources << /Font << /F1 4 0 R >> /XObject << /Im1 6 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream",
        b"<< /Type /XObject /Subtype /Image /Width 640 /Height 480 /ColorSpace /DeviceGray "
        b"/BitsPerComponent 8 /Length %d >>\nstream\n" % len(pixels) + pixels + b"\nendstream",
    ]
    data = bytearray(b"%PDF-1.4\n%\xff\xff\xff\xff\n")
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(b"%d 0 obj\n" % number + obj + b"\nendobj\n")
    xref = len(data)
    data.extend(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        data.extend(b"%010d 00000 n \n" % offset)
    data.extend(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref))
    path.write_bytes(data)


@contextmanager
def compression_choices(ui, action, choices):
    if hasattr(ui, "load_settings"):
        from calibre_plugins.bookpress.settings import CompressionSettings

        def settings():
            return CompressionSettings(
                choices.mode, choices.minimum, choices.destination,
                choices.folder if choices.destination == "export" else "",
                choices.folder if choices.destination == "backup" else "",
            )

        with patch.object(ui, "load_settings", side_effect=settings), \
             patch.object(action, "confirm_compression", return_value="start"), \
             patch.object(action, "edit_settings", return_value=None):
            yield
    else:
        labels = {"lossless": "무손실 압축", "recommended": "권장 압축"}
        names = {"export": "SAVE_TO_FOLDER", "backup": "REPLACE_WITH_FOLDER_BACKUP", "library": "REPLACE_IN_LIBRARY"}

        def choose(*args):
            if args[1] == "Bookpress · 저장 방법":
                return getattr(ui, names[choices.destination]), True
            return labels[choices.mode], True

        prompts = SimpleNamespace(getItem=choose, getInt=lambda *args: (choices.minimum, True))
        with patch.object(ui, "QInputDialog", prompts), \
             patch.object(ui, "QFileDialog", SimpleNamespace(getExistingDirectory=lambda *args: choices.folder)):
            yield


def check_settings(ui, action, jobs, root):
    from calibre_plugins.bookpress.settings import CompressionSettings

    check(ui.load_settings() == CompressionSettings(), "New installations have incorrect defaults")
    has_cpu_priority = hasattr(CompressionSettings, "cpu_priority")
    if has_cpu_priority:
        check(ui.load_settings().cpu_priority == "low", "The default CPU priority must be low")
    before = len(jobs)
    with patch.object(ui.SettingsDialog, "exec", return_value=QDialog.DialogCode.Rejected), \
         patch.object(action, "confirm_compression") as confirm:
        action.qaction.trigger()
        confirm.assert_not_called()
    check(len(jobs) == before, "An unconfigured backup started a job")

    folder = root / "저장한 백업 폴더"
    folder.mkdir()

    def edit(dialog):
        check(not dialog.save_button.isEnabled(), "A folder is required for the default setting")
        if hasattr(dialog, "remove_print_profile"):
            setting = dialog.remove_print_profile
            check(dialog.mode.currentData() == "auto", "Wrong default compression mode")
            check(setting.isChecked() and setting.isEnabled(), "Wrong default profile setting")
            check(dialog.epub_png_to_jpeg.isEnabled(), "EPUB conversion disabled in ebook mode")
            setting.setChecked(False)
        if hasattr(dialog, "rasterize_vectors"):
            check(not dialog.rasterize_vectors.isChecked() and dialog.rasterize_vectors.isEnabled(), "Vector default")
            dialog.rasterize_vectors.setChecked(True)
        from PyQt6.QtWidgets import QPushButton
        dialog.mode.setCurrentIndex(dialog.mode.findData("ebook"))
        next(b for b in dialog.findChildren(QPushButton) if b.text() == "압축 방식 초기화").click()
        if dialog.mode.count() != 6 or dialog.mode.currentData() != "auto":
            raise AssertionError("Reset must select auto among six modes")
        dialog.mode.setCurrentIndex(dialog.mode.findData("light"))
        dialog.minimum.setValue(23)
        if has_cpu_priority:
            check(dialog.cpu_priority.currentData() == "low", "The settings dialog did not select low by default")
            dialog.cpu_priority.setCurrentIndex(dialog.cpu_priority.findData("normal"))
        dialog.backup_folder.field.setText(str(folder))
        check(dialog.save_button.isEnabled(), "A configured folder could not be saved")
        return QDialog.DialogCode.Accepted

    menu_action = next(item for item in action.qaction.menu().actions() if item.text() == "설정…")
    with patch.object(ui.SettingsDialog, "exec", edit):
        menu_action.trigger()
    priority = {"cpu_priority": "normal"} if has_cpu_priority else {}
    if hasattr(CompressionSettings, "remove_print_profile"):
        priority["remove_print_profile"] = False
    if hasattr(CompressionSettings, "rasterize_vectors"):
        priority["rasterize_vectors"] = True
    expected = CompressionSettings(mode="light", minimum_savings=23, backup_folder=str(folder), **priority)
    check(ui.load_settings() == expected, "Settings were not persisted")

    with patch.object(action, "confirm_compression", side_effect=("cancel", "start")) as confirm, \
         patch.object(action, "edit_settings") as edit_again:
        action.qaction.trigger()
        check(len(jobs) == before, "A cancelled confirmation queued a job")
        action.qaction.trigger()
        edit_again.assert_not_called()
    check(len(jobs) == before + 1, "A confirmed run did not queue a job")
    check(all(call.args[0] == expected for call in confirm.call_args_list), "The summary used different settings")
    if has_cpu_priority:
        check("CPU 우선순위 · 보통" in expected.summary(), "The summary omitted the saved CPU priority")
        check(jobs[-1].kwargs["cpu_priority"] == "normal", "The queued job did not receive the saved CPU priority")
        config = ui.JSONConfig("plugins/bookpress")
        saved = config["compression"]
        if hasattr(CompressionSettings, "remove_print_profile"):
            check(jobs[-1].kwargs["remove_print_profile"] is False, "Profile opt-out was not passed to worker")
        if hasattr(CompressionSettings, "rasterize_vectors"):
            check(jobs[-1].kwargs["rasterize_vectors"] is True, "Vector setting missed the worker")
        legacy = {key: value for key, value in saved.items()
                  if key not in ("cpu_priority", "remove_print_profile", "rasterize_vectors")}
        config["compression"] = legacy
        check(ui.load_settings() == CompressionSettings(**legacy), "Older settings were not loaded with low priority")
        config["compression"] = {**legacy, "cpu_priority": ["high"]}
        check(ui.load_settings() == CompressionSettings(**legacy), "An invalid CPU priority did not fall back to low")
        config["compression"] = saved
    jobs.pop()
    print("PASS: first-run settings, persistent values and single compression confirmation")


def check_folder_backup(ui, action, app, jobs, root, book_id, original):
    from calibre_plugins.bookpress import worker

    db = action.gui.current_db.new_api
    action.gui.library_view.get_selected_ids = lambda: (book_id,)
    folder = root / "별도 원본 폴더"
    folder.mkdir()
    filename = f"한글 제목 [{book_id}]_원본"
    existing = folder / f"{filename}.azw3"
    existing.write_bytes(b"existing backup")
    choices = SimpleNamespace(mode="recommended", minimum=10, destination="backup", folder="")
    with compression_choices(ui, action, choices), patch.object(ui, "info_dialog") as result_dialog:
        count = len(jobs)
        action.qaction.trigger()
        check(len(jobs) == count, "An unspecified backup folder queued a replacement")

        choices.folder = str(folder)
        if hasattr(ui, "DEFAULT_MINIMUM_SAVINGS") or hasattr(ui, "load_settings"):
            choices.minimum = 100
            with patch.object(worker, "copy_original") as copy:
                action.qaction.trigger()
                jobs[-1].start_work()
                app.processEvents()
                copy.assert_not_called()
            check(jobs[-1].result[:3] == (0, len(original), 0), jobs[-1].result)
            check("기준 100% 이하" in result_dialog.call_args.kwargs["det_msg"], "Missing the minimum in the result")
            choices.minimum = 10
        with patch.object(worker, "copy_original", return_value=existing):
            action.qaction.trigger()
            jobs[-1].start_work()
            app.processEvents()
        check(jobs[-1].result[:3] == (0, 0, len(original)), jobs[-1].result)
        for fmt, digest in original.items():
            check(db.format_hash(book_id, fmt) == digest, f"Unverified backup replaced {fmt}")

        copy_started, release_copy = Event(), Event()
        original_copy = worker.copy_original

        def slow_copy(*args):
            copy_started.set()
            check(release_copy.wait(10), "Backup test did not release the copy")
            return original_copy(*args)

        action.qaction.trigger()
        with patch.object(worker, "copy_original", side_effect=slow_copy), ThreadPoolExecutor(2) as pool:
            job = pool.submit(jobs[-1].start_work)
            try:
                check(copy_started.wait(5), "The folder backup did not start")
                library_read = pool.submit(db.format_hash, book_id, "AZW3")
                try:
                    digest = library_read.result(timeout=3)
                except TimeoutError as error:
                    raise RuntimeError("A slow folder backup blocked reads from the Calibre library") from error
                check(digest == original["AZW3"], "The library changed before the backup finished")
            finally:
                release_copy.set()
            job.result(timeout=15)
        app.processEvents()
        check(not jobs[-1].failed and jobs[-1].result[:3] == (len(original), 0, 0), jobs[-1].result)

    check(existing.read_bytes() == b"existing backup", "An existing folder backup was overwritten")
    for fmt, digest in original.items():
        number = " (2)" if fmt == "AZW3" else ""
        backup = folder / f"{filename}{number}.{fmt.lower()}"
        check(sha256(backup.read_bytes()).hexdigest() == digest, f"Invalid {fmt} folder backup")
        check(db.format_hash(book_id, fmt) != digest, f"Library {fmt} was not replaced")
        check(not db.has_format(book_id, f"ORIGINAL_{fmt}"), f"Unexpected internal {fmt} backup")
        check(str(backup) in result_dialog.call_args.kwargs["det_msg"], f"Missing {fmt} backup path")
        check(db.add_format(book_id, fmt, str(backup), replace=True, run_hooks=False), f"Could not restore {fmt}")
        check(db.format_hash(book_id, fmt) == digest, f"Folder restore changed {fmt}")

    source = folder / f"{filename} (2).azw3"
    compressed = worker.compress(source, "recommended", root).path
    edited = worker.compress(source, "extreme", root).path

    def edit_during_backup(*args):
        backup = original_copy(*args)
        check(db.add_format(book_id, "AZW3", str(edited), replace=True, run_hooks=False), "Could not edit AZW3")
        return backup

    with patch.object(worker, "copy_original", side_effect=edit_during_backup):
        try:
            worker.replace_library_format(db, book_id, "AZW3", source, compressed, backup_folder=folder)
        except ValueError as error:
            check(str(folder) in str(error), "The verified backup location was not reported")
        else:
            raise RuntimeError("Replacement accepted a library edit made during the folder backup")
    check(db.format_hash(book_id, "AZW3") == sha256(edited.read_bytes()).hexdigest(), "Library edit was overwritten")
    check(db.add_format(book_id, "AZW3", str(source), replace=True, run_hooks=False), "Could not restore AZW3")
    print("PASS: external backup, concurrent library reads and edits, verification, collisions and restore")


def check_replacement_threshold(db, book_id, root):
    from calibre_plugins.bookpress import worker
    from calibre_plugins.bookpress.engine.core import Result

    books = [(book_id, "한글 제목", "AZW3")]
    candidate = root / "compressed.azw3"
    compressor = "compress_book" if hasattr(worker, "compress_book") else "compress"
    for backup_folder in (None, root / "threshold backups"):
        for after in (901, 900, 899):
            should_replace = after == 899
            with patch.object(worker, compressor, return_value=Result(candidate, 1000, after)), \
                 patch.object(worker, "replace_library_format", return_value="backup.azw3") as replace:
                result = worker.export_books(db, books, None, "recommended", None, abort=Event(), log=Mock(),
                                             notifications=Queue(), backup_folder=backup_folder)
                check(result[:4] == (int(should_replace), int(not should_replace), 0,
                      1000 - after if should_replace else 0), result)
                if should_replace:
                    replace.assert_called_once()
                else:
                    replace.assert_not_called()
                    check("기준 10% 이하" in result[-1][0], result)
    print("PASS: 9.9% and 10% kept, 10.1% replaced, both backup locations")


def check_background_compression(worker, source, root, plugin_path):
    with patch.object(worker, "fork_job", wraps=worker.fork_job) as launch:
        result = worker.compress_book(source, "lossless", root, plugin_path)
    check(result.after < result.before and result.path.is_file(), "The worker did not return the compressed EPUB")
    launch.assert_called_once()
    priority = launch.call_args.kwargs["priority"]
    check(priority == "low", "Compression was not launched with low priority")
    if hasattr(os, "getpriority"):
        probe = """
def compress_and_measure(args, kwargs):
    from calibre_plugins.bookpress.worker import run_compression

    result, error = run_compression(*args, **kwargs)
    if error is not None or result[0] is None:
        raise RuntimeError(error or "Missing compressed output")
    return os.getpriority(os.PRIO_PROCESS, 0)
"""
        call = launch.call_args.kwargs
        # Simulate a launcher that left the worker at normal priority.
        niceness = worker.fork_job(probe, "compress_and_measure", args=(call["args"], call["kwargs"]),
                                   priority="normal", no_output=True, module_is_source_code=True)["result"]
        check(niceness >= 10, f"Unexpected worker niceness {niceness}")
        print(f"Worker niceness: {niceness}")
    print("PASS: compression ran in a low-priority Calibre worker process")
    if hasattr(worker, "DEFAULT_CPU_PRIORITY"):
        with patch.object(worker, "fork_job", wraps=worker.fork_job) as launch:
            result = worker.compress_book(source, "lossless", root, plugin_path, cpu_priority="normal")
        check(result.path.is_file(), "The normal-priority worker did not return a compressed EPUB")
        launch.assert_called_once()
        check(launch.call_args.kwargs["priority"] == "normal", "The worker ignored normal priority")
        print("PASS: the Calibre worker can also launch with normal priority")


def check_ebook_pdf(worker, db, book_id, root, plugin_path, digest):
    from calibre_plugins.bookpress.settings import CompressionSettings

    settings = CompressionSettings()
    check(settings.mode == "auto" and "PDF·EPUB" in settings.summary(), settings.summary())
    if hasattr(settings, "rasterize_vectors"):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
        try:
            from pdf_fixture import make_vector_pdf
        finally:
            sys.path.pop(0)
        vector = root / "벡터.pdf"
        make_vector_pdf(vector)
        result = worker.compress_book(vector, "ebook", root, plugin_path, rasterize_vectors=True)
        check(result.path and "벡터 그림 변환 1개" in result.note, result)
        print("PASS: vector option in isolated Calibre worker")
    books = [(book_id, "Reading", fmt) for fmt in ("PDF", "EPUB", "AZW3")]
    out = root / "default"
    out.mkdir()
    result = worker.export_books(db, books, out, settings.mode, plugin_path, abort=Event(), log=Mock(),
                                 notifications=Queue())
    check(result[:3] == (3, 0, 0), result)
    for name in ("*_ebook.pdf", "*_ebook.epub", "*_recommended.azw3"):
        check(len(list(out.glob(name))) == 1, name)

    def run(minimum=10, delete_backup=False):
        return worker.export_books(db, books[:1], None, settings.mode, plugin_path, abort=Event(), log=Mock(),
                                   notifications=Queue(), minimum_savings=minimum, backup_folder=root,
                                   delete_backup=delete_backup)

    result = run(100)
    check(result[:3] == (0, 1, 0) and db.format_hash(book_id, "PDF") == digest, result)
    metadata = db.format_metadata
    calls = []

    def bad_metadata(*args, **kwargs):
        data = metadata(*args, **kwargs)
        if kwargs.get("update_db"):
            calls.append(data)
            if len(calls) == 1:
                return {**data, "size": 0}
        return data

    with patch.object(db, "format_metadata", side_effect=bad_metadata):
        result = run()
    check(result[:3] == (0, 0, 1) and len(calls) == 2, result)
    check(db.format_hash(book_id, "PDF") == digest, "Metadata failure did not roll back")
    result = run()
    check(result[:3] == (1, 0, 0), result)
    backups = list(root.glob("Reading*원본*.pdf"))
    check(len(backups) == 2 and all(worker._sha256(path) == digest for path in backups), backups)
    check(db.format_hash(book_id, "PDF") != digest, "PDF was not replaced")
    check(db.add_format(book_id, "PDF", str(backups[0]), replace=True, run_hooks=False), "Restore failed")
    check(db.format_hash(book_id, "PDF") == digest, "Restored PDF differs")
    with patch.object(worker, "_check_readback", side_effect=OSError("readback failure")):
        result = run(delete_backup=True)
    check(result[:3] == (0, 0, 1) and db.format_hash(book_id, "PDF") == digest, result)
    retained = set(root.glob("Reading*원본*.pdf"))
    check(len(retained) == 3, retained)
    result = run(delete_backup=True)
    check(result[:3] == (1, 0, 0) and db.format_hash(book_id, "PDF") != digest, result)
    check(set(root.glob("Reading*원본*.pdf")) == retained, result)
    check(all(worker._sha256(p) == digest for p in retained), retained)
    check(db.add_format(book_id, "PDF", str(backups[0]), replace=True, run_hooks=False), "Restore failed")
    print("PASS: auto PDF/EPUB/AZW3, threshold, readback, rollback and optional backup cleanup")


def main():
    app = QApplication([])
    plugin = next(plugin for plugin in initialized_plugins() if plugin.name == "Bookpress")
    has_azw3 = plugin.version >= (0, 3, 0)
    from calibre_plugins.bookpress import ui, worker

    # Calibre limits Windows library paths to fewer than 89 characters.
    with TemporaryDirectory(prefix="bp-", dir=os.environ.get("RUNNER_TEMP")) as scratch:
        root = Path(scratch)
        source = root / "책.epub"
        pdf = root / "책.pdf"
        make_pdf(pdf)
        body = b"<html><body>" + b"<p>Readable text.</p>" * 2000 + b"</body></html>"
        with ZipFile(source, "w") as book:
            book.writestr("mimetype", "application/epub+zip")
            book.writestr("META-INF/container.xml",
                          '<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>')
            book.writestr("book.opf", '<package><manifest/><spine/></package>')
            book.writestr("body.xhtml", body)

        db = Cache(DB(str(root / "library")))
        db.init()
        good = db.create_book_entry(Metadata("한글 제목", ["Bookpress"]))
        bad = db.create_book_entry(Metadata("손상된 책", ["Bookpress"]))
        other = db.create_book_entry(Metadata("텍스트 책", ["Bookpress"]))
        invalid = root / "invalid.epub"
        invalid.write_bytes(b"invalid")
        check(db.add_format(good, "EPUB", str(source), run_hooks=False), "Could not add EPUB")
        check(db.add_format(good, "PDF", str(pdf), run_hooks=False), "Could not add PDF")
        check(db.add_format(bad, "EPUB", str(invalid), run_hooks=False), "Could not add invalid EPUB")
        check(db.add_format(other, "TXT", str(invalid), run_hooks=False), "Could not add TXT")
        formats = ("PDF", "EPUB", "AZW3") if has_azw3 else ("PDF", "EPUB")
        if has_azw3:
            azw3 = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "bookpress.azw3"
            check(db.add_format(good, "AZW3", str(azw3), run_hooks=False), "Could not add AZW3")
            protected_data = bytearray(azw3.read_bytes())
            record_zero = unpack_from(">I", protected_data, 78)[0]
            pack_into(">H", protected_data, record_zero + 12, 2)
            protected = root / "protected.azw3"
            protected.write_bytes(protected_data)
            check(db.add_format(bad, "AZW3", str(protected), run_hooks=False), "Could not add protected AZW3")
        original = {fmt: db.format_hash(good, fmt) for fmt in formats}
        failures = 2 if has_azw3 else 1
        refreshes = []
        out = root / "압축 사본"
        out.mkdir()

        gui = QMainWindow()
        gui.current_db = SimpleNamespace(new_api=db)
        gui.library_view = SimpleNamespace(
            get_selected_ids=lambda: (bad, other, good),
            model=lambda: SimpleNamespace(refresh_ids=refreshes.append),
            currentIndex=QModelIndex,
        )
        jobs = []
        gui.job_manager = SimpleNamespace(run_threaded_job=jobs.append)
        action = Main.init_iaction(gui, plugin)
        action.create_action()
        layout_keys = ("action-layout-toolbar", "action-layout-context-menu")
        initial_layouts = {key: tuple(gprefs[key]) for key in layout_keys}
        action.genesis()
        if hasattr(ui, "add_information_actions"):
            check_information(action, plugin)
        if hasattr(ui, "load_settings"):
            check_settings(ui, action, jobs, root)
        if plugin.version >= (0, 1, 1):
            for key in layout_keys:
                check(tuple(gprefs[key]) == (*initial_layouts[key], action.name),
                      f"Bookpress should be added once without changing other items: {key}")
            # Repeat first-run setup with the toolbar already chosen at installation.
            del ui.JSONConfig("plugins/bookpress")["initial_locations_added"]
            gprefs[layout_keys[1]] = initial_layouts[layout_keys[1]]
            action.add_initial_locations()
            for key in layout_keys:
                check(tuple(gprefs[key]) == (*initial_layouts[key], action.name),
                      f"A preselected toolbar or menu item was duplicated: {key}")
                gprefs[key] = initial_layouts[key]
            action.add_initial_locations()
            for key in layout_keys:
                check(tuple(gprefs[key]) == initial_layouts[key], f"Bookpress restored a removed item: {key}")
            print("PASS: default toolbar and book context menu, no duplicate, saved user preference")
        check("pymupdf" not in sys.modules, "Calibre already loaded PyMuPDF before running Bookpress")
        choices = SimpleNamespace(mode="lossless", minimum=100, destination="export", folder=str(out))
        with compression_choices(ui, action, choices), patch.object(ui, "info_dialog") as result_dialog:
            for index, mode in enumerate(("lossless", "recommended", "recommended")):
                choices.mode = mode
                action.qaction.trigger()
                check(len(jobs) == index + 1, "The toolbar action did not queue a job")
                job = jobs[-1]
                job.start_work()
                app.processEvents()
                check(not job.failed, job.details)
                saved, unchanged = (2, 1) if mode == "lossless" else (3, 0)
                expected = (saved, unchanged, failures) if has_azw3 else (2, 0, failures)
                check(job.result[:3] == expected, job.result)
            check(result_dialog.call_count == 3, "The toolbar did not display the results")

        outputs = sorted(out.glob("*.epub"))
        check(len(outputs) == 3, "The repeat run overwrote an EPUB output")
        for output in outputs:
            check(output.stat().st_size < source.stat().st_size, "The EPUB did not shrink")
            with ZipFile(output) as book:
                check(book.read("body.xhtml") == body, "The book content changed")
        if hasattr(worker, "compress_book"):
            check_background_compression(worker, source, root, action.plugin_path)
            check("pymupdf" not in sys.modules, "The GUI process loaded the native PDF engine during compression")
            from calibre_plugins.bookpress.native import load_pymupdf

            load_pymupdf(action.plugin_path)  # Read the compressed test fixtures in this process.
        import pymupdf
        check("bookpress" in Path(pymupdf.__file__).parts, pymupdf.__file__)
        pdf_outputs = sorted(out.glob("*.pdf"))
        check(len(pdf_outputs) == 3, "The repeat run overwrote a PDF output")
        for output in pdf_outputs:
            check(output.stat().st_size < pdf.stat().st_size, "The PDF did not shrink")
            mode = "lossless" if "_lossless" in output.name else "recommended"
            with pymupdf.open(output) as doc:
                check(doc[0].get_text().strip() == "Readable text", "The PDF text changed")
                width = doc[0].get_images()[0][2]
                check(width == 640 if mode == "lossless" else width < 640, "Unexpected PDF image width")
            print(f"PDF {mode}: {pdf.stat().st_size} -> {output.stat().st_size} bytes, image width {width}")
        if has_azw3:
            outputs = sorted(out.glob("*.azw3"))
            check(len(outputs) == 2, "Expected two smaller AZW3 copies and no lossless copy")
            for output in outputs:
                check(output.stat().st_size < azw3.stat().st_size, "The AZW3 did not shrink")
            check_azw3(outputs[0])
            check(db.format_hash(bad, "AZW3") == sha256(protected_data).hexdigest(), "The DRM AZW3 changed")
        print(f"Bundled PyMuPDF {pymupdf.__version__} on {sys.platform}/{platform.machine()}")
        for fmt, digest in original.items():
            check(db.format_hash(good, fmt) == digest, f"The library {fmt} changed")
        check(db.format_hash(bad, "EPUB") == sha256(b"invalid").hexdigest(), "The invalid EPUB changed")
        if plugin.version >= (0, 2, 0):
            choices = SimpleNamespace(mode="lossless", minimum=10, destination="library", folder="")
            with compression_choices(ui, action, choices), patch.object(ui, "info_dialog") as result_dialog:
                action.qaction.trigger()
                first = jobs[-1]
                first.start_work()
                app.processEvents()
                check(not first.failed and first.result[:3] == (2, int(has_azw3), failures), first.result)
                first_pdf = db.format(good, "PDF")
                check(len(first_pdf) < pdf.stat().st_size, "The PDF in the library did not shrink")
                check(len(db.format(good, "EPUB")) < source.stat().st_size, "The EPUB in the library did not shrink")
                for fmt in ("PDF", "EPUB"):
                    check(db.format_hash(good, f"ORIGINAL_{fmt}") == original[fmt], f"Missing {fmt} backup")
                check(not db.has_format(bad, "ORIGINAL_EPUB"), "Invalid book got an original backup")
                if has_azw3:
                    check(not db.has_format(good, "ORIGINAL_AZW3"), "Unchanged AZW3 got a backup")

                choices.mode = "recommended"
                action.qaction.trigger()
                second = jobs[-1]
                second.start_work()
                app.processEvents()
                expected = (2, 1, failures) if has_azw3 else (1, 1, failures)
                check(not second.failed and second.result[:3] == expected, second.result)
                check(len(db.format(good, "PDF")) < len(first_pdf), "The second PDF did not shrink")
                check(db.format_hash(good, "ORIGINAL_PDF") == original["PDF"], "Existing backup overwritten")
                backups = db.list_extra_files(good, pattern="data/Bookpress/*.pdf")
                check(len(backups) == 1 and Path(backups[0].file_path).read_bytes() == first_pdf,
                      "The version immediately before replacement was not kept")
                if has_azw3:
                    check(db.format_hash(good, "ORIGINAL_AZW3") == original["AZW3"], "Missing AZW3 backup")
                    check(not db.has_format(bad, "ORIGINAL_AZW3"), "DRM AZW3 got a backup")
                    replacement = root / "replacement.azw3"
                    replacement.write_bytes(db.format(good, "AZW3"))
                    check(replacement.stat().st_size < azw3.stat().st_size, "The library AZW3 did not shrink")
                    check_azw3(replacement)
                check(len(refreshes) == 2 and result_dialog.call_count == 2, "The affected library view did not refresh")

            for fmt, digest in original.items():
                check(db.restore_original_format(good, f"ORIGINAL_{fmt}"), f"Could not restore {fmt}")
                check(db.format_hash(good, fmt) == digest, f"Restored {fmt} did not match the original")

            if hasattr(ui, "REPLACE_WITH_FOLDER_BACKUP") or hasattr(ui, "load_settings"):
                check_folder_backup(ui, action, app, jobs, root, good, original)
            if hasattr(ui, "DEFAULT_MINIMUM_SAVINGS") or hasattr(ui, "load_settings"):
                check_replacement_threshold(db, good, root)

            from calibre_plugins.bookpress.worker import replace_library_format

            if hasattr(worker, "_replace_pdf"):
                check_ebook_pdf(worker, db, good, root, action.plugin_path, original["PDF"])
            compressed = pdf_outputs[0]
            add_format = db.add_format

            with patch.object(db, "add_format", return_value=False) as failed_backup:
                try:
                    replace_library_format(db, good, "PDF", pdf, compressed)
                except OSError:
                    check(failed_backup.call_count == 1 and failed_backup.call_args.args[1] == "ORIGINAL_PDF",
                          "A replacement was attempted without a confirmed backup")
                else:
                    raise RuntimeError("A replacement succeeded without a confirmed backup")
            check(db.format_hash(good, "PDF") == original["PDF"], "Backup failure changed the original")

            def fail_after_write(book_id, fmt, path, **kwargs):
                added = add_format(book_id, fmt, path, **kwargs)
                if fmt == "PDF" and Path(path) == compressed:
                    raise OSError("Simulated failure after replacing the format")
                return added

            with patch.object(db, "add_format", side_effect=fail_after_write):
                try:
                    replace_library_format(db, good, "PDF", pdf, compressed)
                except OSError as exc:
                    check("Simulated failure" in str(exc), str(exc))
                else:
                    raise RuntimeError("Failed replacement was reported as a success")
            check(db.format_hash(good, "PDF") == original["PDF"], "Failed replacement was not rolled back")
            check(db.format_hash(good, "ORIGINAL_PDF") == original["PDF"], "Rollback discarded the backup")

            check(add_format(good, "PDF", str(compressed), run_hooks=False), "Could not simulate an external edit")
            edited = db.format_hash(good, "PDF")
            try:
                replace_library_format(db, good, "PDF", pdf, pdf_outputs[-1])
            except ValueError:
                check(db.format_hash(good, "PDF") == edited, "Concurrent edit was overwritten")
            else:
                raise RuntimeError("Replacement did not detect the concurrent edit")
            print("PASS: export and replace, backup versions and failures, Calibre restore, rollback, concurrent edit")
        db.close()
        print(f"PASS: installed plugin, bundled PyMuPDF, toolbar action, {', '.join(formats)}, Korean paths, original preservation")


if __name__ == "__main__":
    main()
