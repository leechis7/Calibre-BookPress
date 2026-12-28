"""Version and release information shared by both Bookpress interfaces."""

from html import escape

from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QTabWidget, QTextBrowser, QVBoxLayout

from . import AUTHOR, SUPPORTED_FORMATS, __version__


PROJECT_URL = "https://github.com/leechis7/Calibre-BookPress"
RELEASE_HISTORY = (
    ("0.9.0", (
        "신규 설치와 압축 방식 초기화의 기본값은 자동입니다. 저장한 수동 설정은 유지합니다.",
        "PDF 검증 결과에 따라 원본에서 다시 압축합니다. 실제 압축 방식과 절감률을 확인할 수 있습니다.",
        "Calibre 서재에서 교체한 파일을 다시 읽어 확인합니다. 이번에 만든 외부 백업만 검증 후 삭제하도록 설정할 수 있습니다.",
        "PDF 전자책 고압축에서 ICC 기반 CMYK 그림을 화면용 RGB로 변환하고 조건에 맞는 그림과 투명도 마스크를 함께 축소합니다.",
        "벡터 그리기 명령을 무손실로 최적화합니다. 설정에서 복잡한 그림만 288 dpi JPEG로 변환할 수 있습니다.",
        "화면 차이가 큰 그림은 원본으로 되돌린 뒤 전체 페이지를 다시 검증합니다. 구조와 본문 연결을 확인할 수 있는 태그 PDF도 지원합니다.",
    )),
    ("0.8.0", (
        "PDF·EPUB의 기본 방식을 전자책 고압축으로 변경했습니다. AZW3는 권장 압축을 사용하며 기존에 저장한 설정은 유지됩니다.",
        "PDF의 인쇄용 색상 프로필 제거를 설정할 수 있습니다. 표지의 일부 색상 차이를 허용하고 모든 페이지를 검증합니다.",
        "Calibre에서 전자책 고압축 PDF를 교체할 때 원본 백업과 저장본의 SHA-256을 확인합니다.",
    )),
    ("0.7.2", (
        "독립 앱의 창과 운영체제 실행 아이콘에 Bookpress 로고를 적용했습니다.",
        "독립 앱 설정에 최소 절감률을 추가했습니다. 기본값은 10%이며 기준 이하이면 원본을 유지합니다.",
    )),
    ("0.6.1", (
        "EPUB에서 용량이 줄어드는 불투명 PNG를 JPEG로 변환하고 내부 이미지 링크를 갱신합니다. 기본으로 켜져 있습니다.",
        "EPUB과 PDF를 저장하기 전에 무결성을 검사합니다. PDF는 모든 페이지를 확인합니다.",
        "손실 압축 결과가 검증에 실패하면 무손실로 다시 시도하고, 검증을 통과하지 못하면 원본을 보존합니다.",
    )),
    ("0.5.2", (
        "Calibre 플러그인의 압축을 별도 프로세스에서 실행하며, CPU 우선순위를 선택할 수 있습니다. 기본값은 낮음입니다.",
    )),
    ("0.5.1", (
        "Calibre를 실행한 상태에서 구버전 플러그인을 업데이트할 때 발생하던 설치 오류를 수정했습니다.",
    )),
    ("0.5.0", (
        "독립 앱과 Calibre 플러그인에 버전, 제작자, 개정 이력과 프로젝트 링크를 추가했습니다.",
        "독립 앱은 기본 압축 방식과 저장 위치를 기억합니다. Calibre는 저장된 압축 설정을 한 번에 확인합니다.",
    )),
    ("0.4.0", (
        "Calibre에서 외부 폴더에 원본을 백업하는 서재 교체 방식을 기본으로 설정했습니다.",
        "서재 교체의 최소 절감률을 설정할 수 있게 했습니다. 기본값은 10%입니다.",
        "두 배포 파일의 이름에 버전을 표시합니다.",
    )),
    ("0.3.0", (
        "독립 앱과 Calibre 플러그인에 DRM 없는 AZW3 압축을 추가했습니다.",
        "독립 앱은 지정한 폴더에 압축 실패와 원본 유지 파일도 사유를 붙여 저장합니다.",
    )),
    ("0.2.0", (
        "Windows·macOS·Linux 독립 앱과 Calibre 플러그인으로 PDF·EPUB 압축을 공개 배포했습니다.",
        "Calibre에서 압축 사본 저장과 원본 백업 후 서재 교체를 지원합니다.",
    )),
)


class InformationDialog(QDialog):
    def __init__(self, parent, edition, *, history=False):
        super().__init__(parent)
        self.setWindowTitle("Bookpress 정보")
        self.resize(530, 420)

        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        formats = "·".join(SUPPORTED_FORMATS)
        self.tabs.addTab(self.browser(
            f"<h1>Bookpress v{__version__}</h1>"
            f"<p>{escape(edition)} · {formats} 전자책 압축</p>"
            f"<p><b>제작자</b> {escape(AUTHOR)}<br><b>라이선스</b> AGPL-3.0</p>"
            f'<p><a href="{PROJECT_URL}">GitHub 프로젝트</a></p>'
            f'<p><a href="{PROJECT_URL}/releases">다운로드 및 릴리스 노트</a></p>'
        ), "정보")
        releases = []
        for version, changes in RELEASE_HISTORY:
            items = "".join(f"<li>{escape(change)}</li>" for change in changes)
            releases.append(f"<h2>v{version}</h2><ul>{items}</ul>")
        self.tabs.addTab(self.browser("".join(releases)), "개정 이력")
        self.tabs.setCurrentIndex(int(history))

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("닫기")
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def browser(html):
        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setHtml(html)
        return browser


def add_information_actions(menu, parent, edition):
    menu.addAction("Bookpress 정보", lambda: InformationDialog(parent, edition).exec())
    menu.addAction("개정 이력", lambda: InformationDialog(parent, edition, history=True).exec())
