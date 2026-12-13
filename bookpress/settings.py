"""Qt controls shared by the settings dialogs."""

from PyQt6.QtWidgets import QComboBox, QFileDialog, QHBoxLayout, QLineEdit, QPushButton, QWidget

from .profiles import PROFILES


def mode_picker(selected):
    picker = QComboBox()
    for mode, profile in PROFILES.items():
        picker.addItem(profile.label, mode)
    picker.setCurrentIndex(picker.findData(selected))
    return picker


class FolderPicker(QWidget):
    def __init__(self, path, placeholder="폴더를 선택하세요", *, allow_clear=False):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.field = QLineEdit(path)
        self.field.setReadOnly(True)
        self.field.setPlaceholderText(placeholder)
        self.field.setToolTip(path)
        self.field.textChanged.connect(self.field.setToolTip)
        layout.addWidget(self.field, 1)
        browse = QPushButton("폴더 선택…")
        browse.clicked.connect(self.choose)
        layout.addWidget(browse)
        if allow_clear:
            clear = QPushButton("원본 폴더")
            clear.clicked.connect(self.field.clear)
            layout.addWidget(clear)

    def choose(self):
        path = QFileDialog.getExistingDirectory(self, "저장 폴더 선택", self.path())
        if path:
            self.field.setText(path)

    def path(self):
        return self.field.text()
