from hashlib import file_digest
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from calibre.utils.filenames import sanitize_file_name
from calibre.utils.ipc.simple_worker import WorkerError, fork_job

from .engine.core import Result, compress, copy_original
from .engine.profiles import (
    DEFAULT_EPUB_PNG_TO_JPEG, DEFAULT_RASTERIZE_VECTORS, DEFAULT_REMOVE_PRINT_PROFILE,
    EBOOK_TIMEOUT,
)
from .native import load_pymupdf


DEFAULT_MINIMUM_SAVINGS = 10
DEFAULT_CPU_PRIORITY = "low"
LOW_CPU_NICENESS = 10


def run_compression(source, mode, folder, plugin_path, *, cpu_priority,
                    epub_png_to_jpeg=DEFAULT_EPUB_PNG_TO_JPEG, remove_print_profile=DEFAULT_REMOVE_PRINT_PROFILE,
                    rasterize_vectors=DEFAULT_RASTERIZE_VECTORS):
    """Run in a Calibre worker process, independent of the library and GUI."""
    source = Path(source)
    try:
        # Some Calibre launchers leave POSIX workers at the inherited priority.
        if cpu_priority == "low" and os.name == "posix":
            if os.getpriority(os.PRIO_PROCESS, 0) < LOW_CPU_NICENESS:
                os.setpriority(os.PRIO_PROCESS, 0, LOW_CPU_NICENESS)
        if source.suffix.lower() == ".pdf":
            load_pymupdf(plugin_path)
        result = compress(source, mode, folder, epub_png_to_jpeg=epub_png_to_jpeg,
                          remove_print_profile=remove_print_profile, rasterize_vectors=rasterize_vectors)
    except (ValueError, OSError, RuntimeError, ImportError) as exc:
        return None, str(exc) or type(exc).__name__
    return (str(result.path) if result.path is not None else None, result.before, result.after, result.note), None


def compress_book(source, mode, folder, plugin_path, *, cpu_priority=DEFAULT_CPU_PRIORITY,
                  epub_png_to_jpeg=DEFAULT_EPUB_PNG_TO_JPEG, remove_print_profile=DEFAULT_REMOVE_PRINT_PROFILE,
                  rasterize_vectors=DEFAULT_RASTERIZE_VECTORS):
    ebook_pdf = mode == "ebook" and Path(source).suffix.lower() == ".pdf"
    try:
        result, error = fork_job(
            __name__, "run_compression",
            args=(str(source), mode, str(folder) if folder is not None else None, str(plugin_path)),
            kwargs={"cpu_priority": cpu_priority, "epub_png_to_jpeg": epub_png_to_jpeg,
                    "remove_print_profile": remove_print_profile, "rasterize_vectors": rasterize_vectors},
            # Large books can take several minutes, especially at low priority.
            priority=cpu_priority, timeout=EBOOK_TIMEOUT if ebook_pdf else float("inf"), no_output=True,
        )["result"]
    except WorkerError as exc:
        if ebook_pdf and "hung" in str(exc).lower():
            raise TimeoutError("PDF 고압축 시간이 30분을 초과해 원본을 유지합니다.") from exc
        raise RuntimeError("압축 프로세스가 중단되어 원본을 유지합니다.") from exc
    if error is not None:
        raise ValueError(error)
    path, before, after, note = result
    return Result(Path(path) if path is not None else None, before, after, note=note)


def _sha256(path):
    with Path(path).open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _save_backup(db, book_id, fmt, source, digest):
    original = f"ORIGINAL_{fmt}"
    if not db.has_format(book_id, original):
        if not db.add_format(book_id, original, str(source), replace=False, run_hooks=False):
            raise OSError(f"{original} 백업을 저장할 수 없습니다.")
        if db.format_hash(book_id, original) != digest:
            raise OSError(f"{original} 백업이 원본과 일치하지 않습니다.")
        return original
    if db.format_hash(book_id, original) == digest:
        return original

    # Keep Calibre's existing restore point and archive the current version as a data file.
    relative = f"data/Bookpress/before-{digest[:16]}.{fmt.lower()}"
    db.add_extra_files(book_id, {relative: str(source)}, replace=False)
    backup = next((item for item in db.list_extra_files(book_id, pattern=relative)
                   if item.relpath == relative), None)
    if backup is None or _sha256(backup.file_path) != digest:
        raise OSError(f"교체 직전 백업을 확인할 수 없습니다. {relative}")
    return relative


def _put_format(db, book_id, fmt, path, digest):
    if not db.add_format(book_id, fmt, str(path), replace=True, run_hooks=False):
        raise OSError(f"서재의 {fmt} 파일을 저장할 수 없습니다.")
    if db.format_hash(book_id, fmt) != digest:
        raise OSError(f"서재의 {fmt} 파일이 저장 결과와 일치하지 않습니다.")


def _save_folder_backup(source, folder, digest):
    if not folder.is_dir():
        raise OSError(f"원본 백업 폴더를 찾을 수 없습니다. {folder}")
    path = copy_original(source, folder, "원본")
    if _sha256(path) != digest:
        raise OSError(f"폴더에 저장한 백업이 원본과 일치하지 않습니다. {path}")
    return str(path)


def _replace_pdf(db, book_id, path, expected, previous):
    # Calibre's stream copy can span filesystems. Stage next to the library file for one rename.
    target = Path(db.format_abspath(book_id, "PDF"))
    if target.is_symlink() or not target.is_file():
        raise OSError("서재 PDF 경로를 확인할 수 없습니다.")
    with TemporaryDirectory(prefix=".bookpress-", dir=target.parent) as scratch:
        staged = Path(scratch) / "book.pdf"
        shutil.copyfile(path, staged)
        shutil.copymode(target, staged)
        if _sha256(staged) != expected or _sha256(target) != previous:
            raise ValueError("교체 직전 PDF가 변경되었습니다.")
        os.replace(staged, target)
    metadata = db.format_metadata(book_id, "PDF", allow_cache=False, update_db=True)
    if metadata.get("size") != path.stat().st_size or db.format_hash(book_id, "PDF") != expected:
        raise OSError("저장한 PDF의 크기 또는 SHA-256이 일치하지 않습니다.")


def replace_library_format(db, book_id, fmt, source, compressed, *, backup_folder=None, atomic_pdf=False):
    before, after = _sha256(source), _sha256(compressed)
    # The input is already a private snapshot, so a slow external disk need not lock the library.
    backup = _save_folder_backup(source, backup_folder, before) if backup_folder is not None else None
    with db.write_lock:
        if not db.has_format(book_id, fmt) or db.format_hash(book_id, fmt) != before:
            message = "작업 중 서재 파일이 변경돼 교체하지 않았습니다."
            if backup is not None:
                message += f" 백업 {backup}"
            raise ValueError(message)
        if backup is None:
            backup = _save_backup(db, book_id, fmt, source, before)
        try:
            if atomic_pdf:
                _replace_pdf(db, book_id, compressed, after, before)
            else:
                _put_format(db, book_id, fmt, compressed, after)
        except Exception as exc:
            try:
                if atomic_pdf:
                    current = db.format_hash(book_id, fmt)
                    if current == after:
                        _replace_pdf(db, book_id, source, before, after)
                    elif current != before:
                        raise OSError("서재 PDF가 변경되어 자동 복원을 중단했습니다.")
                elif not db.has_format(book_id, fmt) or db.format_hash(book_id, fmt) != before:
                    _put_format(db, book_id, fmt, source, before)
            except Exception as rollback_error:
                raise OSError(f"교체에 실패했고 자동 복원도 완료하지 못했습니다. 백업 {backup} · "
                              f"{exc} · {rollback_error}") from rollback_error
            raise OSError(f"교체에 실패해 이전 파일을 유지했습니다. 백업 {backup} · {exc}") from exc
    return backup


def export_books(db, books, folder, mode, plugin_path, *, abort, log, notifications,
                 backup_folder=None, minimum_savings=DEFAULT_MINIMUM_SAVINGS, cpu_priority=DEFAULT_CPU_PRIORITY,
                 epub_png_to_jpeg=DEFAULT_EPUB_PNG_TO_JPEG, remove_print_profile=DEFAULT_REMOVE_PRINT_PROFILE,
                 rasterize_vectors=DEFAULT_RASTERIZE_VECTORS):
    if folder is not None and not folder.is_dir():
        raise OSError(f"압축 사본 저장 폴더를 찾을 수 없습니다. {folder}")
    saved = unchanged = failed = savings = 0
    details = []
    total = len(books)
    for index, (book_id, title, fmt) in enumerate(books):
        if abort.is_set():
            break
        label = f"{title} ({fmt})"
        notifications.put((index / total, label))
        try:
            with TemporaryDirectory(prefix="bookpress-calibre-") as scratch:
                filename = sanitize_file_name(title)[:60].strip(" .") or "책"
                source = Path(scratch) / f"{filename} [{book_id}].{fmt.lower()}"
                if not db.copy_format_to(book_id, fmt, str(source)):
                    raise ValueError("서재에서 파일을 복사할 수 없습니다.")
                result = compress_book(source, mode, folder, plugin_path, cpu_priority=cpu_priority,
                                       epub_png_to_jpeg=epub_png_to_jpeg, remove_print_profile=remove_print_profile,
                                       rasterize_vectors=rasterize_vectors)
                backup = None
                keep_original = (
                    folder is None
                    and 100 * (result.before - result.after) <= minimum_savings * result.before
                )
                if result.path is not None and folder is None and not keep_original:
                    if backup_folder is not None:
                        notifications.put((index / total, f"{label} · 원본 백업 중"))
                    backup = replace_library_format(db, book_id, fmt, source, result.path,
                                                    backup_folder=backup_folder,
                                                    atomic_pdf=fmt == "PDF" and mode == "ebook")
        except Exception as exc:
            failed += 1
            message = f"{label} · 오류 · {exc}"
            log.exception(message)
        else:
            if result.path is None:
                unchanged += 1
                message = f"{label} · 용량 변화 없음"
            elif keep_original:
                unchanged += 1
                message = f"{label} · 원본 유지 · 절감률 {result.reduction:.2f}% (기준 {minimum_savings}% 이하)"
            else:
                saved += 1
                savings += result.before - result.after
                destination = f"서재 교체 · 백업 {backup}" if backup else result.path.name
                message = f"{label} · {result.reduction:.1f}% 절감 · {destination}"
                if result.note:
                    message += f" · {result.note}"
            log(message)
        details.append(message)
    notifications.put((1, "완료"))
    return saved, unchanged, failed, savings, details
