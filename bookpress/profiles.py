from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    label: str
    caption: str
    quality: int
    dpi: int
    long_edge: int


DEFAULT_MODE = "auto"
DEFAULT_MINIMUM_SAVINGS = 10
DEFAULT_EPUB_PNG_TO_JPEG = True
DEFAULT_REMOVE_PRINT_PROFILE = True
DEFAULT_RASTERIZE_VECTORS = False
EBOOK_TIMEOUT = 1800
PROFILES = {
    "auto": Profile("자동", "파일별 선택", 0, 0, 0),
    "lossless": Profile("무손실 압축", "원본 화질 보존", 0, 0, 0),
    "light": Profile("낮은 압축", "화질 우선", 92, 240, 3200),
    "recommended": Profile("권장 압축", "화질과 용량의 균형", 82, 160, 2048),
    "extreme": Profile("최대 압축", "용량 우선", 58, 96, 1280),
    "ebook": Profile("전자책 고압축", "PDF·EPUB 손실", 76, 120, 0),
}


def mode_for_format(mode: str, fmt: str) -> str:
    # The reading profile does not define image resizing for Kindle books.
    return "recommended" if mode == "ebook" and fmt == "AZW3" else mode
