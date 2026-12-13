"""Persistent Calibre compression settings and their editor."""

from dataclasses import asdict, dataclass

from calibre.utils.config import JSONConfig
from qt.core import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QSpinBox, QVBoxLayout

from .engine.profiles import DEFAULT_MODE, PROFILES
from .engine.settings import FolderPicker, mode_picker
from .worker import DEFAULT_MINIMUM_SAVINGS


DESTINATIONS = {
    "export": "폴더에 사본 저장",
    "library": "서재 파일 교체 (서재 안에 원본 백업)",
    "backup": "서재 파일 교체 (원본을 다른 폴더에 저장)",
}


@dataclass(frozen=True)
class CompressionSettings:
    mode: str = DEFAULT_MODE
    minimum_savings: int = DEFAULT_MINIMUM_SAVINGS
    destination: str = "backup"
    export_folder: str = ""
    backup_folder: str = ""

    @property
    def folder(self):
        return {"export": self.export_folder, "backup": self.backup_folder}.get(self.destination)

    def summary(self):
        fields = [f"압축 방식 · {PROFILES[self.mode].label}", f"저장 방법 · {DESTINATIONS[self.destination]}"]
        if self.destination != "export":
            fields.insert(1, f"최소 절감률 · {self.minimum_savings}%")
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
    return CompressionSettings(
        mode=mode if isinstance(mode, str) and mode in PROFILES else defaults.mode,
        minimum_savings=minimum if type(minimum) is int and 0 <= minimum <= 100 else defaults.minimum_savings,
        destination=destination if isinstance(destination, str) and destination in DESTINATIONS else defaults.destination,
        export_folder=values["export_folder"] if isinstance(values.get("export_folder"), str) else "",
        backup_folder=values["backup_folder"] if isinstance(values.get("backup_folder"), str) else "",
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
        self.minimum = QSpinBox()
        self.minimum.setRange(0, 100)
        self.minimum.setSuffix("%")
        self.minimum.setValue(settings.minimum_savings)
        self.minimum.setToolTip("서재를 교체하려면 실제 절감률이 이 값을 초과해야 합니다.")
        self.destination = QComboBox()
        for key, label in DESTINATIONS.items():
            self.destination.addItem(label, key)
        self.destination.setCurrentIndex(self.destination.findData(settings.destination))
        self.export_folder = FolderPicker(settings.export_folder)
        self.backup_folder = FolderPicker(settings.backup_folder)
        self.form.addRow("압축 방식", self.mode)
        self.form.addRow("최소 절감률", self.minimum)
        self.form.addRow("저장 방법", self.destination)
        self.form.addRow("사본 저장 폴더", self.export_folder)
        self.form.addRow("원본 백업 폴더", self.backup_folder)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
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
        self.save_button.setEnabled(settings.folder != "")

    def settings(self):
        return CompressionSettings(self.mode.currentData(), self.minimum.value(), self.destination.currentData(),
                                   self.export_folder.path(), self.backup_folder.path())
