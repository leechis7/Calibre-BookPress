from dataclasses import dataclass


@dataclass(frozen=True)
class Profile:
    label: str
    caption: str
    quality: int
    dpi: int
    long_edge: int


DEFAULT_MODE = "recommended"
DEFAULT_MINIMUM_SAVINGS = 10
DEFAULT_EPUB_PNG_TO_JPEG = True
PROFILES = {
    "lossless": Profile("무손실 압축", "원본 화질 보존", 0, 0, 0),
    "light": Profile("낮은 압축", "화질 우선", 92, 240, 3200),
    "recommended": Profile("권장 압축", "화질과 용량의 균형", 82, 160, 2048),
    "extreme": Profile("최대 압축", "용량 우선", 58, 96, 1280),
}
