"""PyInstaller entry point; absolute imports also work outside the package."""

from multiprocessing import freeze_support

from bookpress.__main__ import main


if __name__ == "__main__":
    freeze_support()
    raise SystemExit(main())
