"""Review a finished v0.8 queue, optionally export verified retries outside Calibre."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bookpress import SUPPORTED_FORMATS
from bookpress.core import compress
from bookpress.diagnostics import error_event
from bookpress.runtime import run_ebook_worker


def readonly(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))


def failed_items(queue, library):
    library = library.resolve()
    with readonly(queue) as jobs, readonly(library / "metadata.db") as books:
        if jobs.execute("SELECT 1 FROM queue WHERE state IN ('pending','working','committing','blocked') LIMIT 1").fetchone():
            raise ValueError("진행 중이거나 복구가 필요한 배치입니다. 재시도를 중단합니다.")
        for book, fmt, initial_size, updated in jobs.execute(
                "SELECT book, fmt, initial_size, updated FROM queue WHERE state='failed' ORDER BY book, fmt"):
            if fmt not in SUPPORTED_FORMATS:
                continue
            row = books.execute("SELECT b.path,d.name,d.uncompressed_size FROM books b "
                                "JOIN data d ON d.book=b.id WHERE b.id=? AND d.format=?", (book, fmt)).fetchone()
            source = None
            if row and row[2] == initial_size:
                candidate = library / row[0] / (row[1] + "." + fmt.lower())
                # Old queues have sizes and completion times, not source digests.
                finished = jobs.execute("SELECT unixepoch(?)", (updated,)).fetchone()[0]
                if (finished and candidate.is_file() and not candidate.is_symlink()
                        and candidate.resolve().is_relative_to(library)
                        and candidate.stat().st_size == initial_size and candidate.stat().st_mtime < finished + 1):
                    source = candidate
            yield book, fmt, source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("queue", type=Path)
    parser.add_argument("library", type=Path)
    parser.add_argument("--export", type=Path, help="실제로 재시도할 때만 지정하는 별도 사본 폴더")
    parser.add_argument("--minimum-savings", type=int, default=10)
    args = parser.parse_args()
    if not 0 <= args.minimum_savings <= 100:
        parser.error("최소 절감률은 0~100입니다.")
    if args.export and args.export.resolve().is_relative_to(args.library.resolve()):
        parser.error("서재 외부의 사본 폴더를 선택하세요.")
    items = list(failed_items(args.queue, args.library))
    for book, fmt, source in items:
        event = dict(code="eligible" if source else "missing_or_changed", format=fmt, action="preview")
        if source and args.export:
            try:
                result = compress(source, "auto", args.export, minimum_savings=args.minimum_savings,
                                  ebook_worker=run_ebook_worker)
                event = result.event(fmt, "auto")
            except Exception as exc:
                event = error_event(exc, fmt, "auto")
        print(json.dumps(dict(event, book_id=book), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
