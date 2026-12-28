"""Persistent Calibre compression settings and their editor."""

from dataclasses import asdict, dataclass

from calibre.utils.config import JSONConfig
from qt.core import QCheckBox, QLabel, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QSpinBox, QVBoxLayout

from .engine.profiles import (
    DEFAULT_EPUB_PNG_TO_JPEG, DEFAULT_RASTERIZE_VECTORS, DEFAULT_REMOVE_PRINT_PROFILE,
    DEFAULT_MODE, PROFILES,
)
from .engine.settings import (
    FolderPicker, mode_picker, png_to_jpeg_checkbox,
    print_profile_checkbox, rasterize_vectors_checkbox,
)
from .worker import DEFAULT_CPU_PRIORITY, DEFAULT_MINIMUM_SAVINGS


DESTINATIONS = {
    "export": "폴더에 사본 저장",
    "library": "서재 파일 교체 (서재 안에 원본 백업)",
    "backup": "서재 파일 교체 (원본을 다른 폴더에 저장)",
}
CPU_PRIORITIES = {
    "low": "낮음 (다른 프로그램 우선)",
    "normal": "보통",
}


@dataclass(frozen=True)
class CompressionSettings:
    mode: str = DEFAULT_MODE
    minimum_savings: int = DEFAULT_MINIMUM_SAVINGS
    destination: str = "backup"
    export_folder: str = ""
    backup_folder: str = ""
    cpu_priority: str = DEFAULT_CPU_PRIORITY
    epub_png_to_jpeg: bool = DEFAULT_EPUB_PNG_TO_JPEG
    remove_print_profile: bool = DEFAULT_REMOVE_PRINT_PROFILE
    rasterize_vectors: bool = DEFAULT_RASTERIZE_VECTORS
    delete_backup: bool = False

    @property
    def folder(self):
        return {"export": self.export_folder, "backup": self.backup_folder}.get(self.destination)

    def summary(self):
        fields = [f"압축 방식 · {PROFILES[self.mode].label}"]
        if self.destination != "export":
            fields.append(f"최소 절감률 · {self.minimum_savings}%")
        if self.mode == "auto":
            fields.append("PDF 고압축 → 화질 우선 재시도 → 무손실")
        if self.mode in ("auto", "ebook"):
            fields.append("PDF·EPUB 이미지 손실 압축 · AZW3 권장 압축")
            choice = "검증 통과 시 제거 (색상 변화 가능)" if self.remove_print_profile else "유지"
            fields.append(f"인쇄용 색상 프로필 · {choice}")
            vectors = "288 dpi JPEG 변환 (확대 화질 저하 가능)" if self.rasterize_vectors else "유지"
            fields.append(f"복잡한 벡터 그림 · {vectors}")
        if self.mode != "lossless":
            choice = "켜짐" if self.epub_png_to_jpeg else "꺼짐"
            fields.append(f"EPUB PNG → JPEG · {choice}")
        fields.extend((f"CPU 우선순위 · {CPU_PRIORITIES[self.cpu_priority]}",
                       f"저장 방법 · {DESTINATIONS[self.destination]}"))
        if self.destination == "backup" and self.delete_backup:
            fields.append("서재 교체 검증 후 이번에 만든 원본 백업 삭제")
        if self.folder:
            label = "원본 백업 폴더" if self.destination == "backup" else "사본 저장 폴더"
            fields.append(f"{label} · {self.folder}")
        return "\n".join(fields)


def load_settings():
    values = JSONConfig("plugins/bookpress").get("compression", {})
    defaults = CompressionSettings()
    if not isinstance(values, dict):
        return defaults
    mode = values.get("mode")
    destination = values.get("destination")
    minimum = values.get("minimum_savings")
    cpu_priority = values.get("cpu_priority")
    rasterize_vectors = values.get("rasterize_vectors")
    remove_print_profile = values.get("remove_print_profile")
    epub_png_to_jpeg = values.get("epub_png_to_jpeg")
    if not isinstance(cpu_priority, str) or cpu_priority not in CPU_PRIORITIES:
        cpu_priority = defaults.cpu_priority
    return CompressionSettings(
        mode=mode if isinstance(mode, str) and mode in PROFILES else defaults.mode,
        minimum_savings=minimum if type(minimum) is int and 0 <= minimum <= 100 else defaults.minimum_savings,
        destination=destination if isinstance(destination, str) and destination in DESTINATIONS else defaults.destination,
        export_folder=values["export_folder"] if isinstance(values.get("export_folder"), str) else "",
        backup_folder=values["backup_folder"] if isinstance(values.get("backup_folder"), str) else "",
        cpu_priority=cpu_priority,
        delete_backup=values.get("delete_backup") is True,
        rasterize_vectors=rasterize_vectors if isinstance(rasterize_vectors, bool) else defaults.rasterize_vectors,
        remove_print_profile=(remove_print_profile if isinstance(remove_print_profile, bool)
                              else defaults.remove_print_profile),
        epub_png_to_jpeg=epub_png_to_jpeg if isinstance(epub_png_to_jpeg, bool) else defaults.epub_png_to_jpeg,
    )


def save_settings(settings):
    JSONConfig("plugins/bookpress")["compression"] = asdict(settings)


class SettingsDialog(QDialog):
    def __init__(self, parent, settings):
        super().__init__(parent)
        self.setWindowTitle("Bookpress 설정")
        self.resize(570, 220)
        layout = QVBoxLayout(self)
        self.form = QFormLayout()
        layout.addLayout(self.form)
        self.mode = mode_picker(settings.mode)
        self.remove_print_profile = print_profile_checkbox(settings.remove_print_profile, self.mode)
        self.rasterize_vectors = rasterize_vectors_checkbox(settings.rasterize_vectors, self.mode)
        self.epub_png_to_jpeg = png_to_jpeg_checkbox(settings.epub_png_to_jpeg, self.mode)
        self.minimum = QSpinBox()
        self.minimum.setRange(0, 100)
        self.minimum.setSuffix("%")
        self.minimum.setValue(settings.minimum_savings)
        self.minimum.setToolTip("서재를 교체하려면 실제 절감률이 이 값을 초과해야 합니다.")
        self.cpu_priority = QComboBox()
        for key, label in CPU_PRIORITIES.items():
            self.cpu_priority.addItem(label, key)
        self.cpu_priority.setCurrentIndex(self.cpu_priority.findData(settings.cpu_priority))
        self.cpu_priority.setToolTip("낮음은 CPU가 부족할 때 다른 프로그램에 우선권을 줍니다.")
        self.destination = QComboBox()
        for key, label in DESTINATIONS.items():
            self.destination.addItem(label, key)
        self.destination.setCurrentIndex(self.destination.findData(settings.destination))
        self.export_folder = FolderPicker(settings.export_folder)
        self.backup_folder = FolderPicker(settings.backup_folder)
        self.form.addRow("압축 방식", self.mode)
        self.form.addRow("", QLabel("v0.9.0 기본값은 자동입니다. 기존 수동 선택은 유지됩니다."))
        self.form.addRow("최소 절감률", self.minimum)
        self.form.addRow("PDF 자동·고압축", self.remove_print_profile)
        self.form.addRow("", self.rasterize_vectors)
        self.form.addRow("EPUB 이미지", self.epub_png_to_jpeg)
        self.form.addRow("CPU 우선순위", self.cpu_priority)
        self.form.addRow("저장 방법", self.destination)
        self.form.addRow("사본 저장 폴더", self.export_folder)
        self.form.addRow("원본 백업 폴더", self.backup_folder)
        self.delete_backup = QCheckBox("교체 검증 후 이번에 만든 외부 원본 백업 삭제")
        self.delete_backup.setChecked(settings.delete_backup)
        self.form.addRow("", self.delete_backup)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        reset = buttons.addButton("압축 방식 초기화", QDialogButtonBox.ButtonRole.ResetRole)
        reset.clicked.connect(lambda: self.mode.setCurrentIndex(self.mode.findData(DEFAULT_MODE)))
        self.save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        self.save_button.setText("저장")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.destination.currentIndexChanged.connect(self.update_destination)
        self.export_folder.field.textChanged.connect(self.update_destination)
        self.backup_folder.field.textChanged.connect(self.update_destination)
        self.update_destination()

    def update_destination(self):
        settings = self.settings()
        self.form.setRowVisible(self.minimum, settings.destination != "export")
        self.form.setRowVisible(self.export_folder, settings.destination == "export")
        self.form.setRowVisible(self.backup_folder, settings.destination == "backup")
        self.form.setRowVisible(self.delete_backup, settings.destination == "backup")
        self.save_button.setEnabled(settings.folder != "")

    def settings(self):
        return CompressionSettings(self.mode.currentData(), self.minimum.value(), self.destination.currentData(),
                                   self.export_folder.path(), self.backup_folder.path(),
                                   cpu_priority=self.cpu_priority.currentData(),
                                   delete_backup=self.delete_backup.isChecked(),
                                   rasterize_vectors=self.rasterize_vectors.isChecked(),
                                   remove_print_profile=self.remove_print_profile.isChecked(),
                                   epub_png_to_jpeg=self.epub_png_to_jpeg.isChecked())
