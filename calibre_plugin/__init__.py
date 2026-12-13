from calibre.customize import InterfaceActionBase

from .engine import AUTHOR, VERSION


class BookpressPlugin(InterfaceActionBase):
    name = "Bookpress"
    description = "Compress PDF, EPUB and AZW3 books, then export copies or replace library formats with backups."
    supported_platforms = ["windows", "osx", "linux"]
    author = AUTHOR
    version = VERSION
    minimum_calibre_version = (8, 0, 0)
    actual_plugin = "calibre_plugins.bookpress.ui:BookpressAction"
