"""Install Bookpress while an older engine is still cached by Calibre."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from calibre.customize.ui import add_plugin, initialized_plugins


def main():
    if any(plugin.name == "Bookpress" for plugin in initialized_plugins()):
        raise RuntimeError("Run the upgrade check with an isolated, empty Calibre configuration")

    with TemporaryDirectory(prefix="bookpress-upgrade-") as directory:
        older = Path(directory) / "old.zip"
        with ZipFile(older, "w") as archive:
            archive.writestr("plugin-import-name-bookpress.txt", "")
            archive.writestr("engine/__init__.py", "VERSION = (0, 3, 0)\n")
            archive.writestr("__init__.py", """from calibre.customize import InterfaceActionBase
from .engine import VERSION

class BookpressPlugin(InterfaceActionBase):
    name = 'Bookpress'
    version = VERSION
    actual_plugin = 'calibre_plugins.bookpress.ui:BookpressAction'
""")
        add_plugin(str(older))
        from calibre_plugins.bookpress import engine

        if engine.VERSION != (0, 3, 0) or hasattr(engine, "AUTHOR"):
            raise RuntimeError("The older engine was not loaded")
        candidate = Path(sys.argv[-1]).resolve()
        plugin = add_plugin(str(candidate))
        installed = next(plugin for plugin in initialized_plugins() if plugin.name == "Bookpress")
        version = ".".join(map(str, plugin.version))
        if (candidate.name != f"Bookpress-Calibre-v{version}.zip" or installed.version != plugin.version
                or installed.author != "Chaekang Lee"):
            raise RuntimeError(f"Incorrect metadata after upgrade: {installed.version}, {installed.author}")
        print(f"PASS: installed Bookpress {version} over a loaded 0.3.0 engine")


if __name__ == "__main__":
    main()
