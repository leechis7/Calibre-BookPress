"""Launch compression workers in both Python and packaged applications."""

import multiprocessing
import os
import sys
from pathlib import Path
from time import monotonic

from .core import copy_original
from .profiles import DEFAULT_RASTERIZE_VECTORS, EBOOK_TIMEOUT


UNCHANGED = "원본유지-용량감소없음"
BELOW_MINIMUM = "원본유지-절감률기준이하"
WORKER_FAILED = "압축실패-엔진오류"


def failure_suffix(error: Exception) -> str:
    if isinstance(error, TimeoutError):
        return "압축실패-시간초과"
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


def _ebook_job(source, destination, channel, options):
    with channel:
        try:
            from .ebook_pdf import compress_ebook_pdf

            note = compress_ebook_pdf(source, destination, lambda done, total: channel.send((done, total)),
                                      **options)
        except Exception as exc:
            channel.send(str(exc) or type(exc).__name__)
        else:
            channel.send({"note": note})


def run_ebook_worker(source, destination, progress, *, remove_print_profile, rasterize_vectors=DEFAULT_RASTERIZE_VECTORS):
    # Only the parent can publish a verified candidate. Native crashes leave it private.
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    options = dict(remove_print_profile=remove_print_profile, rasterize_vectors=rasterize_vectors)
    worker = context.Process(target=_ebook_job, args=(source, destination, sender, options))
    deadline = monotonic() + EBOOK_TIMEOUT
    with receiver, sender:
        worker.start()
        sender.close()
        try:
            while True:
                remaining = deadline - monotonic()
                if remaining <= 0 or not receiver.poll(remaining):
                    raise TimeoutError("PDF 고압축 시간이 30분을 초과해 원본을 유지합니다.")
                message = receiver.recv()
                if isinstance(message, dict):
                    worker.join(max(0, deadline - monotonic()))
                    if worker.exitcode != 0:
                        raise RuntimeError("PDF 고압축 엔진이 정상적으로 종료되지 않았습니다.")
                    return message["note"]
                if isinstance(message, str):
                    raise ValueError(message)
                progress(*message)
        except EOFError as exc:
            raise RuntimeError("PDF 고압축 엔진이 중단되어 원본을 유지합니다.") from exc
        finally:
            if worker.is_alive():
                worker.kill()
            worker.join()
            worker.close()
