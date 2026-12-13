import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from . import SUPPORTED_FORMATS, __version__
from .profiles import DEFAULT_EPUB_PNG_TO_JPEG, DEFAULT_MODE, PROFILES


def desktop():
    os.environ["BOOKPRESS_PYTHON"] = sys.executable
    try:
        from .gui import launch
    except ModuleNotFoundError as exc:
        if exc.name != "PyQt6":
            raise
        calibre = shutil.which("calibre-debug")
        if not calibre:
            sys.exit("화면을 열려면 PyQt6 또는 Calibre가 필요합니다.")
        script = str(Path(__file__).with_name("gui.py").resolve())
        os.execl(calibre, calibre, "-e", script)
    return launch()


def main():
    formats = "·".join(SUPPORTED_FORMATS)
    parser = argparse.ArgumentParser(prog="bookpress", description=f"{formats} 전자책 압축")
    parser.add_argument("--version", action="version", version=f"Bookpress {__version__}")
    parser.add_argument("files", type=Path, nargs="*", help=f"{formats} 파일")
    parser.add_argument("-m", "--mode", choices=PROFILES, default=DEFAULT_MODE,
                        help="압축 방식 (기본값 recommended)")
    parser.add_argument("-o", "--output-dir", type=Path, help="압축본과 원본 사본을 모을 폴더")
    parser.add_argument("--epub-png-to-jpeg", action=argparse.BooleanOptionalAction,
                        default=DEFAULT_EPUB_PNG_TO_JPEG, help="EPUB의 불투명 PNG를 JPEG로 변환 (기본값 켜짐)")
    parser.add_argument("--events", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.files:
        if len(sys.argv) > 1:
            parser.error(f"압축할 {formats} 파일을 지정하세요.")
        return desktop()

    from .core import compress
    from .runtime import UNCHANGED, failure_suffix, original_copy_event

    def emit(**event):
        print(json.dumps(event), flush=True)

    def progress(done, total):
        emit(progress=int(100 * done / total) if total else 0)

    failed = False
    for source in args.files:
        try:
            result = compress(source, args.mode, args.output_dir, progress if args.events else None,
                              epub_png_to_jpeg=args.epub_png_to_jpeg)
        except Exception as exc:
            event = {"error": str(exc) or type(exc).__name__}
            event.update(original_copy_event(source, args.output_dir, failure_suffix(exc)))
        else:
            event = dict(path=str(result.path) if result.path else None, before=result.before,
                         after=result.after, reduction=result.reduction)
            if result.path is None:
                event.update(original_copy_event(source, args.output_dir, UNCHANGED))
        failed |= "error" in event or "copy_error" in event
        if args.events:
            emit(**event)
            continue
        if "error" in event:
            print(f"{source.name} · 오류 · {event['error']}", file=sys.stderr)
        elif event["path"]:
            print(f"{source.name} · {event['before']:,} → {event['after']:,} B "
                  f"({event['reduction']:.1f}% 절감) · {event['path']}")
        elif "original_copy" not in event and "copy_error" not in event:
            print(f"{source.name} · 용량이 줄지 않아 원본만 유지했습니다.")
        if "original_copy" in event:
            print(f"{source.name} · 원본 사본 저장 · {event['original_copy']}")
        if "copy_error" in event:
            print(f"{source.name} · 원본 사본 저장 실패 · {event['copy_error']}", file=sys.stderr)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
