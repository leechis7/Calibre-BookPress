import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from . import SUPPORTED_FORMATS, __version__
from .profiles import (
    DEFAULT_EPUB_PNG_TO_JPEG, DEFAULT_RASTERIZE_VECTORS, DEFAULT_REMOVE_PRINT_PROFILE,
    DEFAULT_MODE, PROFILES,
)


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
                        help="압축 방식 (기본값 auto · PDF는 검증 결과에 따라 선택, EPUB은 ebook, AZW3는 recommended)")
    parser.add_argument("-o", "--output-dir", type=Path, help="압축본과 원본 사본을 모을 폴더")
    parser.add_argument("--minimum-savings", type=int, default=0, metavar="PERCENT",
                        help="이 절감률 이하에서는 원본 유지 (0~100, 기본값 0)")
    parser.add_argument("--remove-print-profile", action=argparse.BooleanOptionalAction,
                        default=DEFAULT_REMOVE_PRINT_PROFILE,
                        help="PDF 자동 및 전자책 고압축에서 검증을 통과하면 인쇄용 색상 프로필 제거 (기본값 켜짐)")
    parser.add_argument("--rasterize-vectors", action=argparse.BooleanOptionalAction,
                        default=DEFAULT_RASTERIZE_VECTORS,
                        help="PDF 자동 및 전자책 고압축에서 복잡한 벡터 그림만 288 dpi JPEG로 변환 (기본값 꺼짐)")
    parser.add_argument("--epub-png-to-jpeg", action=argparse.BooleanOptionalAction,
                        default=DEFAULT_EPUB_PNG_TO_JPEG, help="EPUB의 불투명 PNG를 JPEG로 변환 (기본값 켜짐)")
    if sys.platform.startswith("linux"):
        parser.add_argument("--install-desktop", action="store_true",
                            help="독립 앱을 프로그램 메뉴에 등록")
    parser.add_argument("--events", action="store_true", help="진행률과 파일별 결과를 JSON Lines로 출력")
    args = parser.parse_args()
    if not 0 <= args.minimum_savings <= 100:
        parser.error("최소 절감률은 0부터 100까지 지정해 주세요.")
    if getattr(args, "install_desktop", False):
        if not getattr(sys, "frozen", False):
            parser.error("Linux용 Bookpress 실행 파일에서만 프로그램 메뉴에 등록할 수 있습니다.")
        if args.files:
            parser.error("프로그램 메뉴에 등록할 때는 전자책 파일을 함께 지정할 수 없습니다.")
        from .desktop import install_linux_launcher

        try:
            launcher = install_linux_launcher(Path(sys.executable))
        except OSError as exc:
            parser.exit(1, f"Bookpress를 프로그램 메뉴에 등록할 수 없습니다. {exc}\n")
        print(f"프로그램 메뉴에 Bookpress를 등록했습니다 · {launcher}")
        return 0
    if not args.files:
        if len(sys.argv) > 1:
            parser.error(f"압축할 {formats} 파일을 지정하세요.")
        return desktop()

    if args.events:
        # MuPDF prints some recoverable diagnostics to stdout by default.
        # Set the destination before importing it, also in spawned workers.
        os.environ["PYMUPDF_MESSAGE"] = "fd:2"

    from .core import compress
    from .diagnostics import error_event, mode_label
    from .runtime import (BELOW_MINIMUM, UNCHANGED, failure_suffix, original_copy_event,
                          original_retention_reason, run_ebook_worker)

    def emit(**event):
        print(json.dumps(event), flush=True)

    def progress(done, total):
        emit(progress=int(100 * done / total) if total else 0)

    failed = False
    for source in args.files:
        fmt = source.suffix[1:].upper()
        try:
            result = compress(source, args.mode, args.output_dir, progress if args.events else None,
                              minimum_savings=args.minimum_savings, epub_png_to_jpeg=args.epub_png_to_jpeg,
                              remove_print_profile=args.remove_print_profile, rasterize_vectors=args.rasterize_vectors,
                              ebook_worker=run_ebook_worker)
        except Exception as exc:
            event = error_event(exc, fmt, args.mode)
            event.update(original_copy_event(source, args.output_dir, failure_suffix(exc)))
        else:
            event = result.event(fmt, args.mode)
            if result.note:
                event["note"] = result.note
            if result.path is None:
                reason = UNCHANGED
                if result.skipped_reduction is not None:
                    reason = BELOW_MINIMUM
                    event["minimum_savings"] = args.minimum_savings
                event.update(original_copy_event(source, args.output_dir, reason))
        event["source"] = str(source.absolute())
        if "copy_error" in event:
            event.update(copy_code="io_error", copy_stage="original_copy")
        failed |= "error" in event or "copy_error" in event
        if args.events:
            emit(**event)
            continue
        if "error" in event:
            print(f"{source.name} · 원본 유지 [{event['code']}] · {event['error']}", file=sys.stderr)
        elif event["path"]:
            print(f"{source.name} · {mode_label(result.selected_mode)} · {event['before']:,} → {event['after']:,} B "
                  f"({event['reduction']:.1f}% 절감) · {event['path']}")
        else:
            print(f"{source.name} · 원본 유지 · {original_retention_reason(event)}")
        if "note" in event:
            print(f"{source.name} · {event['note']}")
        if "original_copy" in event:
            print(f"{source.name} · 원본 사본 저장 · {event['original_copy']}")
        if "copy_error" in event:
            print(f"{source.name} · 원본 사본 저장 실패 · {event['copy_error']}", file=sys.stderr)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
