"""Qt controls shared by the settings dialogs."""

from PyQt6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLineEdit, QPushButton, QWidget

from .profiles import PROFILES


def mode_picker(selected):
    picker = QComboBox()
    for mode, profile in PROFILES.items():
        picker.addItem(profile.label + (f" ({profile.caption} · AZW3 권장)" if mode in ("auto", "ebook") else ""), mode)
    picker.setCurrentIndex(picker.findData(selected))
    return picker


def png_to_jpeg_checkbox(enabled, mode):
    checkbox = QCheckBox("PNG를 JPEG로 변환")
    checkbox.setChecked(enabled)
    checkbox.setToolTip("EPUB에서 변환 후 용량이 줄어드는 불투명 이미지에 적용합니다. 무손실 압축에서는 PNG를 유지합니다.")
    checkbox.setEnabled(mode.currentData() != "lossless")
    mode.currentIndexChanged.connect(lambda: checkbox.setEnabled(mode.currentData() != "lossless"))
    return checkbox


def print_profile_checkbox(enabled, mode):
    checkbox = QCheckBox("인쇄용 색상 프로필 제거")
    checkbox.setChecked(enabled)
    checkbox.setToolTip("자동 또는 전자책 고압축에서 적용합니다. 화면이나 인쇄 색상이 달라질 수 있습니다. "
                        "제거본이 검증을 통과하지 못하면 프로필을 유지합니다.")
    checkbox.setEnabled(mode.currentData() in ("auto", "ebook"))
    mode.currentIndexChanged.connect(lambda: checkbox.setEnabled(mode.currentData() in ("auto", "ebook")))
    return checkbox


def rasterize_vectors_checkbox(enabled, mode):
    checkbox = QCheckBox("복잡한 벡터 그림을 이미지로 변환 (288 dpi)")
    checkbox.setChecked(enabled)
    checkbox.setToolTip("자동 또는 전자책 고압축에서 적용합니다. JPEG 품질 85로 변환하고 투명도를 유지합니다. "
                        "크게 확대할 때 선이 흐려질 수 있으며 처리 시간이 늘어납니다.")
    checkbox.setEnabled(mode.currentData() in ("auto", "ebook"))
    mode.currentIndexChanged.connect(lambda: checkbox.setEnabled(mode.currentData() in ("auto", "ebook")))
    return checkbox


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
