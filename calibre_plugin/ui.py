from functools import partial
from pathlib import Path

from calibre.gui2 import Dispatcher, error_dialog, gprefs, info_dialog
from calibre.gui2.actions import InterfaceAction
from calibre.gui2.threaded_jobs import ThreadedJob
from calibre.utils.config import JSONConfig
from qt.core import QDialog, QMessageBox, QModelIndex, Qt, QToolButton

from .engine import SUPPORTED_FORMATS
from .engine.about import add_information_actions
from .settings import SettingsDialog, load_settings, save_settings
from .worker import export_books


SUPPORTED_LABEL = "·".join(SUPPORTED_FORMATS)


class BookpressAction(InterfaceAction):
    name = "Bookpress"
    action_spec = ("Bookpress로 압축", "save.png", f"선택한 {SUPPORTED_LABEL} 압축", None)
    action_add_menu = True
    action_menu_clone_qaction = "선택한 책 압축"
    popup_type = QToolButton.ToolButtonPopupMode.MenuButtonPopup
    dont_add_to = frozenset({"toolbar-device", "context-menu-device", "menubar-device"})

    def genesis(self):
        self.qaction.triggered.connect(self.compress_selection)
        menu = self.qaction.menu()
        menu.addSeparator()
        menu.addAction("설정…", self.edit_settings)
        add_information_actions(menu, self.gui, "Calibre 플러그인")
        self.add_initial_locations()

    def add_initial_locations(self):
        settings = JSONConfig("plugins/bookpress")
        if settings.get("initial_locations_added", False):
            return

        # Calibre builds its toolbars and book menus after action genesis.
        for location in ("toolbar", "context-menu"):
            key = f"action-layout-{location}"
            layout = tuple(gprefs[key])
            if self.name not in layout:
                gprefs[key] = (*layout, self.name)
        settings["initial_locations_added"] = True

    def location_selected(self, loc):
        self.qaction.setEnabled(loc == "library")

    def edit_settings(self):
        dialog = SettingsDialog(self.gui, load_settings())
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        settings = dialog.settings()
        save_settings(settings)
        return settings

    def confirm_compression(self, settings, count):
        dialog = QMessageBox(self.gui)
        dialog.setWindowTitle("Bookpress · 압축 확인")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(f"파일 {count}개를 압축합니다.")
        dialog.setInformativeText(settings.summary())
        start = dialog.addButton("압축 시작", QMessageBox.ButtonRole.AcceptRole)
        edit = dialog.addButton("설정 변경", QMessageBox.ButtonRole.ActionRole)
        cancel = dialog.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(start)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        clicked = dialog.clickedButton()
        if clicked is start:
            return "start"
        return "edit" if clicked is edit else "cancel"

    def compress_selection(self):
        db = self.gui.current_db.new_api
        selected = tuple(self.gui.library_view.get_selected_ids())
        books = [(book_id, db.field_for("title", book_id) or str(book_id), fmt)
                 for book_id in selected for fmt in SUPPORTED_FORMATS if db.has_format(book_id, fmt)]
        if not books:
            info_dialog(self.gui, "Bookpress", f"서재에서 {SUPPORTED_LABEL} 파일이 있는 책을 선택하세요.", show=True)
            return

        settings = load_settings()
        while True:
            if settings.folder == "":
                settings = self.edit_settings()
                if settings is None:
                    return
            choice = self.confirm_compression(settings, len(books))
            if choice == "start":
                break
            if choice != "edit":
                return
            updated = self.edit_settings()
            if updated is not None:
                settings = updated

        folder = Path(settings.export_folder) if settings.destination == "export" else None
        backup_folder = Path(settings.backup_folder) if settings.destination == "backup" else None
        refresh_ids = tuple(dict.fromkeys(book_id for book_id, _, _ in books)) if folder is None else ()
        job = ThreadedJob(
            "bookpress", f"Bookpress · 파일 {len(books)}개 압축", export_books,
            (db, books, folder, settings.mode, self.plugin_path),
            {"backup_folder": backup_folder, "minimum_savings": settings.minimum_savings,
             "delete_backup": settings.destination == "backup" and settings.delete_backup,
             "remove_print_profile": settings.remove_print_profile, "rasterize_vectors": settings.rasterize_vectors,
             "cpu_priority": settings.cpu_priority, "epub_png_to_jpeg": settings.epub_png_to_jpeg},
            Dispatcher(partial(self.compression_finished, db=db, refresh_ids=refresh_ids)),
            killable=False,
        )
        self.gui.job_manager.run_threaded_job(job)

    def compression_finished(self, job, *, db, refresh_ids):
        if refresh_ids and self.gui.current_db.new_api is db:
            view = self.gui.library_view
            model = view.model()
            model.refresh_ids(refresh_ids)
            current = view.currentIndex()
            if current.isValid():
                model.current_changed(current, QModelIndex())
        if job.failed:
            error_dialog(self.gui, "Bookpress", "압축 작업을 완료하지 못했습니다.",
                         det_msg=job.details, show=True)
            return
        saved, unchanged, failed, savings, details = job.result
        operation = "교체" if refresh_ids else "저장"
        info_dialog(self.gui, "Bookpress", f"{saved}개 {operation} · {unchanged}개 원본 유지 · {failed}개 오류\n"
                    f"{savings:,} B 절감", det_msg="\n".join(details), show=True)
