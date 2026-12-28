"""File handling shared by the desktop and command-line interfaces."""

import errno
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from stat import S_ISREG
from tempfile import TemporaryDirectory

from . import SUPPORTED_FORMATS
from .profiles import (
    DEFAULT_EPUB_PNG_TO_JPEG, DEFAULT_RASTERIZE_VECTORS, DEFAULT_REMOVE_PRINT_PROFILE,
    DEFAULT_MODE, PROFILES, mode_for_format,
)


@dataclass(frozen=True)
class Result:
    path: Path | None
    before: int
    after: int
    skipped_reduction: float | None = None
    note: str | None = None

    @property
    def reduction(self) -> float:
        return 100 * (self.before - self.after) / self.before


def _publish(temp: Path, target: Path) -> None:
    # Hard links provide atomic publication without replacing a concurrent writer.
    try:
        os.link(temp, target)
        return
    except OSError as exc:
        if exc.errno not in (errno.EPERM, errno.EOPNOTSUPP, errno.ENOSYS, errno.EXDEV):
            raise
    # Some removable drives and network shares do not support hard links.
    with temp.open("rb") as src:
        dest = target.open("xb")
        try:
            with dest:
                shutil.copyfileobj(src, dest, 1024 * 1024)
        except BaseException:
            target.unlink(missing_ok=True)
            raise


def _publish_numbered(temp: Path, directory: Path, source: Path, suffix: str) -> Path:
    index = 1
    while True:
        number = f" ({index})" if index > 1 else ""
        target = directory / f"{source.stem}_{suffix}{number}{source.suffix}"
        try:
            _publish(temp, target)
            return target
        except FileExistsError:
            index += 1


def _same_version(original: os.stat_result, current: os.stat_result) -> bool:
    return os.path.samestat(original, current) and (
        original.st_size, original.st_mtime_ns
    ) == (current.st_size, current.st_mtime_ns)


def copy_original(source: Path, output_dir: Path, reason: str) -> Path:
    source = source.expanduser().absolute()
    original = source.stat()
    if not S_ISREG(original.st_mode):
        raise OSError(f"일반 파일만 복사할 수 있습니다. {source}")
    directory = output_dir.expanduser().absolute()
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".bookpress-", dir=directory) as scratch:
        temp = Path(scratch) / "original"
        shutil.copyfile(source, temp)
        if not _same_version(original, source.stat()) or temp.stat().st_size != original.st_size:
            raise OSError("복사 중 원본이 변경되었습니다.")
        return _publish_numbered(temp, directory, source, reason)


def compress(
    source: Path,
    mode: str = DEFAULT_MODE,
    output_dir: Path | None = None,
    progress: Callable[[int, int], None] | None = None,
    *,
    minimum_savings: int = 0,
    epub_png_to_jpeg: bool = DEFAULT_EPUB_PNG_TO_JPEG,
    remove_print_profile: bool = DEFAULT_REMOVE_PRINT_PROFILE,
    rasterize_vectors: bool = DEFAULT_RASTERIZE_VECTORS,
    ebook_worker: Callable | None = None,
) -> Result:
    source = Path(source).expanduser().absolute()
    if mode not in PROFILES:
        raise ValueError("압축 방식을 확인해 주세요.")
    if type(minimum_savings) is not int or not 0 <= minimum_savings <= 100:
        raise ValueError("최소 절감률은 0부터 100까지의 정수로 지정해 주세요.")
    extension = source.suffix.lower()
    mode = mode_for_format(mode, extension[1:].upper())
    ebook_pdf = extension == ".pdf" and mode == "ebook"
    if ebook_pdf:
        if ebook_worker is None:
            from .ebook_pdf import compress_ebook_pdf

            ebook_worker = compress_ebook_pdf
        engine = partial(ebook_worker, remove_print_profile=remove_print_profile, rasterize_vectors=rasterize_vectors)
    elif extension == ".pdf":
        from .pdf import compress_pdf

        engine = compress_pdf
    elif extension == ".epub":
        from .epub import compress_epub

        engine = partial(compress_epub, png_to_jpeg=epub_png_to_jpeg)
    elif extension == ".azw3":
        from .azw3 import compress_azw3

        engine = compress_azw3
    else:
        raise ValueError(f"{'·'.join(SUPPORTED_FORMATS)} 파일만 지원합니다.")
    if not source.is_file():
        raise FileNotFoundError(f"파일을 찾을 수 없습니다. {source}")
    original = source.stat()
    if not original.st_size:
        raise ValueError("파일이 비어 있습니다.")
    directory = Path(output_dir).expanduser().absolute() if output_dir else source.parent
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".bookpress-", dir=directory) as scratch:
        temp = Path(scratch) / ("book" + extension)
        report = progress or (lambda done, total: None)
        note = None
        if ebook_pdf:
            note = engine(source, temp, report)
            written = True
        else:
            written = engine(source, temp, mode, report)
        if not _same_version(original, source.stat()):
            raise ValueError("압축 중 원본이 변경되었습니다. 다시 시도해 주세요.")
        if written is False:
            return Result(None, original.st_size, original.st_size)
        after = temp.stat().st_size
        if not after:
            raise ValueError("압축 결과가 비어 있습니다.")
        if after >= original.st_size:
            return Result(None, original.st_size, original.st_size)
        savings = 100 * (original.st_size - after)
        if savings <= minimum_savings * original.st_size:
            return Result(None, original.st_size, original.st_size, savings / original.st_size)
        target = _publish_numbered(temp, directory, source, mode)
        return Result(target, original.st_size, after, note=note)
