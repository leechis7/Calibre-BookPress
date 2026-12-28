"""Native Qt desktop interface. Each book runs in a separate Python process."""

import json
import os
import sys
from pathlib import Path

from PyQt6.QtCore import QPointF, QProcess, QProcessEnvironment, QRectF, QSettings, Qt, QThreadPool, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QFont, QIcon, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import (
    QApplication, QButtonGroup, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView,
    QLabel, QMenu, QMessageBox, QPushButton, QSpinBox, QStackedWidget, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

ROOT = Path(__file__).resolve().parent.parent
if __package__ == "bookpress":
    from . import SUPPORTED_FORMATS, __version__
    from .about import add_information_actions
    from .desktop import APP_ICON, DESKTOP_ID
    from .profiles import (
        DEFAULT_EPUB_PNG_TO_JPEG, DEFAULT_MINIMUM_SAVINGS, DEFAULT_MODE, DEFAULT_RASTERIZE_VECTORS,
        DEFAULT_REMOVE_PRINT_PROFILE, PROFILES, mode_for_format,
    )
    from .runtime import WORKER_FAILED, original_copy_event, original_retention_reason, worker_command
    from .settings import (
        FolderPicker, mode_picker, png_to_jpeg_checkbox,
        print_profile_checkbox, rasterize_vectors_checkbox,
    )
else:  # Calibre's bundled Qt is also usable without installing PyQt6.
    sys.path.insert(0, str(ROOT))
    from bookpress import SUPPORTED_FORMATS, __version__
    from bookpress.about import add_information_actions
    from bookpress.desktop import APP_ICON, DESKTOP_ID
    from bookpress.profiles import (
        DEFAULT_EPUB_PNG_TO_JPEG, DEFAULT_MINIMUM_SAVINGS, DEFAULT_MODE, DEFAULT_RASTERIZE_VECTORS,
        DEFAULT_REMOVE_PRINT_PROFILE, PROFILES, mode_for_format,
    )
    from bookpress.runtime import WORKER_FAILED, original_copy_event, original_retention_reason, worker_command
    from bookpress.settings import (
        FolderPicker, mode_picker, png_to_jpeg_checkbox,
        print_profile_checkbox, rasterize_vectors_checkbox,
    )

BOOK_EXTENSIONS = tuple(f".{fmt.lower()}" for fmt in SUPPORTED_FORMATS)
BOOK_FILTER = " ".join(f"*{name}" for ext in BOOK_EXTENSIONS for name in (ext, ext.upper()))
DEFAULT_SAVE_HINT = "기준을 넘는 압축본만 저장합니다."
FOLDER_SAVE_HINT = "압축본과 원본 사본을 모읍니다. 압축되지 않은 파일은 이름에 사유를 붙입니다."
TEAL = "#086857"
INK = "#172e2c"
MUTED = "#5d706e"
CENTER = Qt.AlignmentFlag.AlignCenter
STYLE = """
QWidget { color: #172e2c; font-size: 14px; }
QWidget#window { background: #fafbf9; }
QLabel#brand { font-size: 25px; font-weight: 800; }
QLabel#section { font-size: 16px; font-weight: 700; }
QLabel#quiet { color: #5d706e; font-size: 13px; }
QLabel#prompt { font-size: 19px; font-weight: 700; }
QPushButton { padding: 8px 15px; background: white; border: 1px solid #cddad5;
              border-radius: 8px; font-weight: 600; }
QPushButton:hover { background: #edf5f1; border-color: #80b4a7; }
QPushButton:focus { border: 2px solid #168773; }
QPushButton:disabled { color: #92a39e; border-color: #dee6e2; }
QPushButton#primary { background: #086857; color: white; border: none; padding: 12px 25px; }
QPushButton#primary:hover { background: #075749; }
QPushButton#primary:disabled { background: #dbe6e2; color: #72847e; }
QPushButton#plain { color: #086857; background: transparent; border: 0; padding: 6px; }
QPushButton#plain:hover { background: #e8f2ed; }
QFrame#drop { background: #f0f7f3; border: 2px dashed #a1c5b8; border-radius: 15px; }
QTreeWidget { background: white; border: 1px solid #dae4df; border-radius: 10px;
              outline: none; selection-background-color: #dfefe7; selection-color: #172e2c; }
QTreeWidget::item { padding: 9px 5px; }
QHeaderView::section { background: #edf3f0; color: #506761; border: none;
                       font-weight: 600; padding: 8px 6px; font-size: 13px; }
QFrame#rule { background: #dae4df; max-height: 1px; }
QToolTip { background-color: #172e2c; color: white; padding: 5px; }
"""


def label(text, style="quiet"):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(style)
    return widget


def button(text, action, style=""):
    widget = QPushButton(text)
    widget.setObjectName(style)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.clicked.connect(action)
    return widget


def size_text(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:,.0f} B" if unit == "B" else f"{n:,.1f} {unit}"
        n /= 1024


class BookArt(QWidget):
    """Three clothbound books drawn at the screen's native resolution."""

    def __init__(self, small=False):
        super().__init__()
        width, height = (37, 37) if small else (108, 80)
        self.setFixedSize(width, height)
        self.small = small

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        if self.small:
            p.setBrush(QColor(TEAL))
            p.drawRoundedRect(0, 0, 37, 37, 10, 10)
            for x, color, angle in [(8, "#ffffff", 0), (15, "#b1decb", 0), (25, "#f9bf60", -14)]:
                p.save()
                p.translate(x, 28)
                p.rotate(angle)
                p.setBrush(QColor(color))
                p.drawRoundedRect(0, -19, 5, 19, 1, 1)
                p.restore()
            return
        p.setBrush(QColor("#d5e7de"))
        p.drawEllipse(QRectF(4, 64, 100, 10))
        for x, y, width, color, reverse in [
            (12, 49, 83, "#185b51", False), (20, 32, 77, "#e2a445", True),
            (11, 15, 79, "#29987f", False),
        ]:
            p.save()
            if reverse:
                p.translate(x * 2 + width, 0)
                p.scale(-1, 1)
            p.setBrush(QColor(color))
            p.drawRoundedRect(x, y, width, 18, 7, 7)
            p.drawRect(x + width - 10, y, 10, 18)
            p.setBrush(QColor("#fffaf0"))
            p.drawRoundedRect(x + 9, y + 3, width - 10, 12, 4, 4)
            p.setBrush(QColor("#e2ddd0"))
            p.drawRect(x + 13, y + 9, width - 16, 1)
            p.restore()
        p.setBrush(QColor("#e67d55"))
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in
                                 [(63, 23), (73, 23), (73, 41), (68, 37), (63, 41)]]))


class ModeButton(QPushButton):
    def __init__(self, mode):
        super().__init__()
        self.profile = PROFILES[mode]
        self.setAccessibleName(self.profile.label)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(136, 85)
        self.setToolTip(f"{self.profile.label} · {self.profile.caption}")

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(.65)
        active = self.isChecked()
        accent = active or self.hasFocus()
        p.setPen(QPen(QColor(TEAL if accent else "#d4dfda"), 2 if accent else 1))
        p.setBrush(QColor("#e6f4ed" if active else "#f0f6f3" if self.underMouse() else "#ffffff"))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 11, 11)
        p.setPen(QPen(QColor(TEAL if active else "#aabbb5"), 1.5))
        center = QPointF(self.width() - 22, 26)
        p.drawEllipse(center, 7, 7)
        if active:
            p.setBrush(QColor(TEAL))
            p.drawEllipse(center, 3.5, 3.5)
        font = p.font()
        font.setPixelSize(16)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(TEAL if active else INK))
        p.drawText(15, 32, self.profile.label)
        font.setPixelSize(13)
        font.setBold(False)
        p.setFont(font)
        p.setPen(QColor(MUTED))
        p.drawText(15, 61, self.profile.caption)


class DefaultsDialog(QDialog):
    def __init__(self, parent, mode, folder, epub_png_to_jpeg, minimum_savings, remove_print_profile,
                 rasterize_vectors=DEFAULT_RASTERIZE_VECTORS):
        super().__init__(parent)
        self.setWindowTitle("Bookpress 설정")
        self.resize(580, 205)
        form = QFormLayout(self)
        self.mode = mode_picker(mode)
        self.minimum = QSpinBox()
        self.minimum.setRange(0, 100)
        self.minimum.setSuffix("%")
        self.minimum.setValue(minimum_savings)
        self.minimum.setToolTip("실제 절감률이 이 값을 초과할 때 압축본을 저장합니다.")
        self.epub_png_to_jpeg = png_to_jpeg_checkbox(epub_png_to_jpeg, self.mode)
        self.remove_print_profile = print_profile_checkbox(remove_print_profile, self.mode)
        self.rasterize_vectors = rasterize_vectors_checkbox(rasterize_vectors, self.mode)
        self.folder = FolderPicker(folder, "각 원본 파일과 같은 폴더", allow_clear=True)
        form.addRow("기본 압축 방식", self.mode)
        form.addRow("", QLabel("v0.9.0 기본값은 자동입니다. 기존 수동 선택은 유지됩니다."))
        form.addRow("최소 절감률", self.minimum)
        form.addRow("PDF 자동·고압축", self.remove_print_profile)
        form.addRow("", self.rasterize_vectors)
        form.addRow("EPUB 이미지", self.epub_png_to_jpeg)
        form.addRow("기본 저장 위치", self.folder)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        reset = buttons.addButton("압축 방식 초기화", QDialogButtonBox.ButtonRole.ResetRole)
        reset.clicked.connect(lambda: self.mode.setCurrentIndex(self.mode.findData(DEFAULT_MODE)))
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("저장")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


class Window(QWidget):
    original_copy_finished = pyqtSignal(dict)

    def __init__(self, preferences=None):
        super().__init__()
        self.setWindowTitle(f"Bookpress v{__version__} · 전자책 압축")
        self.setObjectName("window")
        self.setAcceptDrops(True)
        self.resize(960, 660)
        self.setMinimumSize(734, 625)
        self.books = []
        self.preferences = preferences if preferences is not None else QSettings("Bookpress", "Bookpress")
        self.output_dir = None
        self.busy = False
        self.stop_requested = False
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self.read_events)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.process_error)
        self.original_copy_finished.connect(self.show_result)
        self.process.setWorkingDirectory(str(ROOT))
        env = QProcessEnvironment.systemEnvironment()
        if not getattr(sys, "frozen", False) and "calibre" in sys.executable.lower():
            env.remove("LD_LIBRARY_PATH")
            env.remove("PYTHONHOME")
        env.insert("PYTHONDONTWRITEBYTECODE", "1")
        self.process.setProcessEnvironment(env)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 25, 32, 25)
        layout.setSpacing(15)
        header = QHBoxLayout()
        header.setSpacing(12)
        header.addWidget(BookArt(small=True))
        header.addWidget(label("Bookpress", "brand"))
        header.addStretch()
        header.addWidget(label(f"{'  ·  '.join(SUPPORTED_FORMATS)}   전자책 압축"))
        self.settings_button = button("설정", self.edit_settings)
        header.addWidget(self.settings_button)
        help_button = QPushButton("도움말")
        help_menu = QMenu(help_button)
        add_information_actions(help_menu, self, "독립 앱")
        help_button.setMenu(help_menu)
        header.addWidget(help_button)
        layout.addLayout(header)
        self.stack = QStackedWidget()
        drop = QFrame()
        drop.setObjectName("drop")
        box = QVBoxLayout(drop)
        box.setSpacing(10)
        box.addStretch()
        box.addWidget(BookArt(), alignment=CENTER)
        box.addWidget(label("여기에 전자책을 끌어다 놓으세요", "prompt"), alignment=CENTER)
        box.addWidget(label("여러 권을 한 번에 압축할 수 있어요."), alignment=CENTER)
        box.addSpacing(4)
        box.addWidget(button("파일 선택", self.pick, "primary"), alignment=CENTER)
        box.addStretch()
        self.stack.addWidget(drop)
        queue = QWidget()
        listing = QVBoxLayout(queue)
        listing.setContentsMargins(0, 0, 0, 0)
        tools = QHBoxLayout()
        self.count = label("", "section")
        tools.addWidget(self.count)
        tools.addStretch()
        self.remove = button("선택 삭제", self.remove_selected, "plain")
        self.clear = button("전체 비우기", self.clear_books, "plain")
        self.add = button("+  파일 추가", self.pick)
        for btn in (self.remove, self.clear, self.add):
            tools.addWidget(btn)
        listing.addLayout(tools)
        self.table = QTreeWidget()
        self.table.setColumnCount(4)
        self.table.setHeaderLabels(["파일 이름", "원본 용량", "압축 후", "상태"])
        self.table.setRootIsDecorated(False)
        self.table.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.table.setAcceptDrops(False)
        self.table.header().setStretchLastSection(False)
        self.table.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in [(1, 112), (2, 112), (3, 225)]:
            self.table.setColumnWidth(column, width)
        self.table.itemDoubleClicked.connect(self.open_result)
        self.table.itemSelectionChanged.connect(self.update_remove)
        listing.addWidget(self.table)
        self.stack.addWidget(queue)
        layout.addWidget(self.stack, 1)
        modes = QHBoxLayout()
        modes.addWidget(label("압축 방식", "section"))
        modes.addStretch()
        self.info = label("")
        modes.addWidget(self.info)
        layout.addSpacing(4)
        layout.addLayout(modes)
        options = QHBoxLayout()
        options.setSpacing(10)
        self.group = QButtonGroup(self)
        self.modes = {}
        for mode in PROFILES:
            option = ModeButton(mode)
            self.group.addButton(option)
            options.addWidget(option, 1)
            self.modes[mode] = option
            option.clicked.connect(self.update_mode)
        layout.addLayout(options)
        location = QHBoxLayout()
        location.addWidget(label("저장 위치", "section"))
        location.addSpacing(10)
        self.folder = label("각 원본 파일과 같은 폴더")
        self.folder.setMinimumWidth(0)
        location.addWidget(self.folder, 1)
        self.reset = button("원본 폴더", self.reset_folder, "plain")
        self.reset.hide()
        self.choose = button("폴더 변경", self.choose_folder)
        location.addWidget(self.reset)
        location.addWidget(self.choose)
        layout.addLayout(location)
        rule = QFrame()
        rule.setObjectName("rule")
        rule.setFixedHeight(1)
        layout.addWidget(rule)
        bottom = QHBoxLayout()
        self.status = label("")
        self.status.setWordWrap(True)
        bottom.addWidget(self.status, 1)
        self.open_folder = button("결과 폴더 열기", self.reveal)
        self.open_folder.hide()
        bottom.addWidget(self.open_folder)
        self.start = button("압축 시작", self.start_or_stop, "primary")
        self.start.setMinimumWidth(136)
        self.start.setEnabled(False)
        bottom.addWidget(self.start)
        layout.addLayout(bottom)
        self.apply_defaults()

    def saved_mode(self):
        mode = self.preferences.value("compression/mode", DEFAULT_MODE)
        return mode if isinstance(mode, str) and mode in PROFILES else DEFAULT_MODE

    def saved_folder(self):
        folder = self.preferences.value("compression/folder", "")
        return folder if isinstance(folder, str) else ""

    def saved_epub_png_to_jpeg(self):
        return self.preferences.value("compression/epub_png_to_jpeg", DEFAULT_EPUB_PNG_TO_JPEG, type=bool)

    def saved_minimum_savings(self):
        try:
            value = self.preferences.value("compression/minimum_savings", DEFAULT_MINIMUM_SAVINGS, type=int)
        except (TypeError, ValueError):
            return DEFAULT_MINIMUM_SAVINGS
        return value if 0 <= value <= 100 else DEFAULT_MINIMUM_SAVINGS

    def apply_defaults(self):
        self.minimum_savings = self.saved_minimum_savings()
        self.remove_print_profile = self.preferences.value(
            "compression/remove_print_profile", DEFAULT_REMOVE_PRINT_PROFILE, type=bool)
        self.rasterize_vectors = self.preferences.value(
            "compression/rasterize_vectors", DEFAULT_RASTERIZE_VECTORS, type=bool)
        self.modes[self.saved_mode()].setChecked(True)
        self.update_mode()
        self.set_output_folder(self.saved_folder())

    def edit_settings(self):
        dialog = DefaultsDialog(self, self.saved_mode(), self.saved_folder(),
                                self.saved_epub_png_to_jpeg(), self.minimum_savings, self.remove_print_profile,
                                self.rasterize_vectors)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.preferences.setValue("compression/mode", dialog.mode.currentData())
        self.preferences.setValue("compression/minimum_savings", dialog.minimum.value())
        self.preferences.setValue("compression/epub_png_to_jpeg", dialog.epub_png_to_jpeg.isChecked())
        self.preferences.setValue("compression/remove_print_profile", dialog.remove_print_profile.isChecked())
        self.preferences.setValue("compression/rasterize_vectors", dialog.rasterize_vectors.isChecked())
        self.preferences.setValue("compression/folder", dialog.folder.path())
        self.preferences.sync()
        self.apply_defaults()

    def update_mode(self):
        self.mode = next(key for key, btn in self.modes.items() if btn.isChecked())
        profile = PROFILES[self.mode]
        if self.mode == "auto":
            self.info.setText("PDF 고압축 → 화질 우선 재시도 → 무손실 · EPUB 고압축 · AZW3 권장")
            return
        if self.mode == "ebook":
            choice = "제거 시도" if self.remove_print_profile else "유지"
            vectors = "벡터 288 dpi" if self.rasterize_vectors else "벡터 유지"
            self.info.setText(f"PDF {profile.dpi} dpi · {vectors} · 인쇄 프로필 {choice} · EPUB 손실 · AZW3 권장")
            return
        self.info.setText(
            f"PDF 목표 {profile.dpi} dpi   ·   AZW3 이미지 긴 변 {profile.long_edge:,} px"
            + ("   ·   EPUB PNG → JPEG" if self.saved_epub_png_to_jpeg() else "")
            if profile.dpi else "PDF·EPUB 파일 구조 최적화 · AZW3 원본 유지"
        )

    def pick(self):
        files, _ = QFileDialog.getOpenFileNames(self, "전자책 선택", "", f"전자책 ({BOOK_FILTER})")
        self.add_files(files)

    def dragEnterEvent(self, event):
        if not self.busy and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not self.busy:
            self.add_files([url.toLocalFile() for url in event.mimeData().urls()])
            event.acceptProposedAction()

    def add_files(self, files):
        skipped = 0
        for filename in files:
            path = Path(filename).absolute()
            if path in self.books:
                continue
            if path.suffix.lower() not in BOOK_EXTENSIONS or not path.is_file():
                skipped += 1
                continue
            self.books.append(path)
            row = QTreeWidgetItem([path.name, size_text(path.stat().st_size), "—", "대기 중"])
            row.setToolTip(0, str(path))
            self.table.addTopLevelItem(row)
        self.refresh()
        if skipped:
            self.status.setText(f"지원하지 않는 파일 {skipped}개를 건너뛰었습니다.")

    def update_remove(self):
        self.remove.setEnabled(not self.busy and bool(self.table.selectedItems()))

    def remove_selected(self):
        for row in self.table.selectedItems():
            index = self.table.indexOfTopLevelItem(row)
            self.table.takeTopLevelItem(index)
            self.books.pop(index)
        self.refresh()

    def clear_books(self):
        self.books.clear()
        self.table.clear()
        self.refresh()

    def idle_hint(self):
        hint = FOLDER_SAVE_HINT if self.output_dir else DEFAULT_SAVE_HINT
        return f"최소 절감률 {self.minimum_savings}%  ·  {hint}"

    def refresh(self):
        self.count.setText(f"선택한 전자책  {len(self.books)}권")
        self.stack.setCurrentIndex(int(bool(self.books)))
        self.start.setEnabled(bool(self.books))
        self.start.setText("압축 시작")
        self.open_folder.hide()
        self.status.setText(self.idle_hint())
        self.update_remove()

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "저장할 폴더 선택")
        if folder:
            self.set_output_folder(folder)

    def reset_folder(self):
        self.set_output_folder("")

    def set_output_folder(self, folder):
        self.output_dir = Path(folder) if folder else None
        self.folder.setText(self.folder.fontMetrics().elidedText(folder, Qt.TextElideMode.ElideMiddle, 330)
                            if folder else "각 원본 파일과 같은 폴더")
        self.folder.setToolTip(folder)
        self.reset.setVisible(bool(folder))
        self.status.setText(self.idle_hint())

    def open_result(self, row, column):
        path = row.data(0, Qt.ItemDataRole.UserRole)
        if path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def reveal(self):
        row = self.table.currentItem()
        path = row.data(0, Qt.ItemDataRole.UserRole) if row else None
        folder = Path(path).parent if path else self.last_output.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def set_busy(self, value):
        self.busy = value
        for widget in [self.add, self.clear, self.reset, self.choose, self.settings_button, *self.modes.values()]:
            widget.setEnabled(not value)
        self.update_remove()
        self.start.setEnabled(True)
        self.start.setText("현재 파일 후 중지" if value else "다시 압축")

    def start_or_stop(self):
        if self.busy:
            self.stop_requested = True
            self.start.setText("중지 예정")
            self.start.setEnabled(False)
            return
        self.set_busy(True)
        self.stop_requested = False
        self.index = self.saved = self.copied = self.errors = self.savings = 0
        self.open_folder.hide()
        for i in range(len(self.books)):
            row = self.table.topLevelItem(i)
            row.setText(2, "—")
            row.setText(3, "대기 중")
            row.setForeground(3, QColor(MUTED))
            row.setToolTip(3, "")
            row.setData(0, Qt.ItemDataRole.UserRole, None)
        self.run_next()

    def run_next(self):
        if self.index == len(self.books) or self.stop_requested:
            skipped = self.index - self.saved - self.errors
            summary = f"압축본 {self.saved}권  ·  {size_text(self.savings)} 절감"
            if self.copied:
                summary += f"  ·  원본 사본 {self.copied}권 저장"
            if skipped:
                summary += f"  ·  원본 유지 {skipped}권"
            if self.errors:
                summary += f"  ·  오류 {self.errors}권"
            if self.index < len(self.books):
                summary += "  ·  중지됨"
            if self.errors == 1 and len(self.books) == 1 and not self.copied:
                summary = self.row.toolTip(3)
            self.status.setText(summary)
            self.open_folder.setVisible(bool(self.saved or self.copied))
            self.set_busy(False)
            return
        fmt = self.books[self.index].suffix[1:].upper()
        mode = mode_for_format(self.mode, fmt)
        self.status.setText(f"{self.index + 1} / {len(self.books)}권  ·  {PROFILES[mode].label} 중")
        self.row = self.table.topLevelItem(self.index)
        self.table.scrollToItem(self.row)
        self.row.setText(3, "압축 중")
        self.result = {}
        program, args = worker_command()
        args.extend(["--events", "--mode", mode, "--minimum-savings", str(self.minimum_savings)])
        if fmt == "PDF" and mode in ("auto", "ebook") and not self.remove_print_profile:
            args.append("--no-remove-print-profile")
        if fmt == "PDF" and mode in ("auto", "ebook") and self.rasterize_vectors:
            args.append("--rasterize-vectors")
        if fmt == "EPUB" and not self.saved_epub_png_to_jpeg():
            args.append("--no-epub-png-to-jpeg")
        if self.output_dir:
            args.extend(["-o", str(self.output_dir)])
        args.append(str(self.books[self.index]))
        self.process.start(program, args)

    def read_events(self):
        while self.process.canReadLine():
            line = bytes(self.process.readLine())
            try:
                data = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if "progress" in data:
                self.row.setText(3, f"압축 중  {data['progress']}%")
            else:
                self.result = data

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.result = {"error": "압축 엔진을 시작할 수 없습니다."}
            self.stop_requested = True
            self.finished()

    def finished(self, *args):
        self.read_events()
        detail = bytes(self.process.readAllStandardError()).decode(errors="replace").strip()
        result = self.result or {"error": detail or "압축 엔진이 중단되었습니다."}
        if self.output_dir and set(result) == {"error"}:
            # The worker never reported a result or attempted a copy.
            source, folder = self.books[self.index], self.output_dir

            def save_original():
                event = original_copy_event(source, folder, WORKER_FAILED)
                self.original_copy_finished.emit({**result, **event})

            self.row.setText(3, "오류 · 원본 사본 저장 중")
            QThreadPool.globalInstance().start(save_original)
            return
        self.show_result(result)

    def show_result(self, result):
        path = result.get("path") or result.get("original_copy")
        if path:
            self.last_output = Path(path)
            self.row.setData(0, Qt.ItemDataRole.UserRole, path)
        if result.get("original_copy"):
            self.copied += 1
        if "before" in result:
            self.row.setText(1, size_text(result["before"]))
            self.row.setText(2, size_text(result["after"]))
        if "error" in result or "copy_error" in result:
            messages = [result["error"]] if "error" in result else []
            if "copy_error" in result:
                messages.append("원본 사본 저장 실패 · " + result["copy_error"])
            if path:
                messages.append("원본 사본 저장 · " + path)
            self.row.setText(3, "오류 · 원본 사본 저장" if path else "오류 · " + messages[0])
            self.row.setToolTip(3, "\n".join(messages))
            self.row.setForeground(3, QColor("#b1422e"))
            self.errors += 1
        elif result.get("path"):
            selected = PROFILES.get(result.get("selected_mode"))
            label = selected.label + " · " if selected else ""
            self.row.setText(3, f"{label}{result['reduction']:.1f}% 절감")
            note = "\n".join(filter(None, [result.get("note"),
                                          *(a.get("detail") for a in result.get("attempts", []))]))
            self.row.setToolTip(3, (note + "\n" if note else "") + path + "\n두 번 클릭하면 파일을 엽니다.")
            self.row.setForeground(3, QColor(TEAL))
            self.saved += 1
            self.savings += result["before"] - result["after"]
        else:
            reason = original_retention_reason(result)
            self.row.setText(3, "원본 유지 · " + ("절감률 기준 이하" if "skipped_reduction" in result else reason))
            self.row.setToolTip(3, f"{reason}\n원본 사본 저장 · {path}" if path else reason)
        self.index += 1
        self.run_next()

    def closeEvent(self, event):
        if self.busy:
            event.ignore()
            QMessageBox.information(self, "압축 중", "현재 파일의 압축이 끝나면 창을 닫을 수 있습니다.")
        else:
            event.accept()


def launch():
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Bookpress")
    app.setWindowIcon(QIcon(str(APP_ICON)))
    if sys.platform.startswith("linux"):
        app.setDesktopFileName(DESKTOP_ID)
    app.setStyle("Fusion")
    font = QFont()
    font.setFamilies(["NanumSquare Neo", "Noto Sans CJK KR", "Malgun Gothic", "Apple SD Gothic Neo", "Sans Serif"])
    app.setFont(font)
    app.setStyleSheet(STYLE)
    window = Window()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(launch())
