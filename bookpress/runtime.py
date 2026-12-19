"""Launch compression workers in both Python and packaged applications."""

import os
import sys
from pathlib import Path

from .core import copy_original


UNCHANGED = "원본유지-용량감소없음"
BELOW_MINIMUM = "원본유지-절감률기준이하"
WORKER_FAILED = "압축실패-엔진오류"


def failure_suffix(error: Exception) -> str:
    if isinstance(error, OSError):
        return "압축실패-입출력오류"
    message = str(error)
    for token, reason in (
        ("DRM", "DRM"),
        ("암호화", "암호화"),
        ("서명", "전자서명"),
        ("파일이 비어", "빈파일"),
        ("원본이 변경", "원본변경"),
        ("손상", "파일오류"),
        ("형식", "형식오류"),
        ("지원", "지원안함"),
    ):
        if token in message:
            return f"압축실패-{reason}"
    return "압축실패-처리오류"


def original_retention_reason(event: dict) -> str:
    if "skipped_reduction" in event:
        return f"절감률 {event['skipped_reduction']:.2f}% (기준 {event['minimum_savings']}% 이하)"
    return "용량 변화 없음"


def original_copy_event(source: Path, directory: Path | None, reason: str) -> dict[str, str]:
    if directory is None:
        return {}
    try:
        return {"original_copy": str(copy_original(source, directory, reason))}
    except OSError as exc:
        return {"copy_error": str(exc) or type(exc).__name__}


def worker_command():
    if getattr(sys, "frozen", False):
        # A frozen executable is the application, not a Python interpreter.
        return sys.executable, []
    python = os.environ.get("BOOKPRESS_PYTHON", sys.executable)
    if Path(python).name.lower() == "pythonw.exe":
        # Workers need stdout for the JSON progress protocol.
        python = str(Path(python).with_name("python.exe"))
    return python, ["-m", "bookpress"]
