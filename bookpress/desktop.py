"""Bookpress icon and Linux desktop registration."""

import os
from pathlib import Path
import shutil


DESKTOP_ID = "io.github.leechis7.bookpress"
APP_ICON = Path(__file__).with_name("assets") / "icon.png"


def _desktop_argument(value: str) -> str:
    # Desktop entries unescape the value before parsing the command line.
    quoted = "".join("\\" + char if char in '\\"$`' else char for char in value.replace("%", "%%"))
    escaped = quoted.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return f'"{escaped}"'


def install_linux_launcher(executable: Path) -> Path:
    data = Path(os.environ.get("XDG_DATA_HOME", ""))
    if not data.is_absolute():
        data = Path.home() / ".local" / "share"
    icon = data / "icons" / "hicolor" / "512x512" / "apps" / f"{DESKTOP_ID}.png"
    launcher = data / "applications" / f"{DESKTOP_ID}.desktop"

    # Pass the path as a positional argument to keep it out of the shell script.
    command = " ".join(("/bin/sh", "-c", _desktop_argument('exec "$0"'),
                        _desktop_argument(str(executable.absolute()))))
    icon.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(APP_ICON, icon)
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text(
        '[Desktop Entry]\n'
        'Type=Application\n'
        'Name=Bookpress\n'
        'Comment=Compress ebooks\n'
        'Comment[ko]=전자책 압축\n'
        f'Exec={command}\n'
        f'Icon={DESKTOP_ID}\n'
        'Terminal=false\n'
        'Categories=Office;\n'
        'StartupWMClass=Bookpress\n',
        encoding="utf-8",
    )
    return launcher
