"""Small, deterministic inputs for cross-architecture PDF engine comparisons."""
from pathlib import Path
import sys
import zlib

import pymupdf

from test_compression import make_pdf


def tag(doc):
    page = doc[0]
    stream = page.get_contents()[-1]
    doc.update_stream(stream, b"/Artwork <</MCID 0>> BDC " + doc.xref_stream(stream) + b" EMC")
    root, parent, item = (doc.get_new_xref() for _ in range(3))
    doc.update_object(root, f"<</Type/StructTreeRoot/K [{item} 0 R]/ParentTree {parent} 0 R"
                           "/RoleMap<</Artwork/Figure>>/ClassMap<</Block<</O/Layout/Placement/Block>>>>>>")
    doc.update_object(parent, f"<</Nums[0 [{item} 0 R]]>>")
    doc.update_object(item, f"<</Type/StructElem/P {root} 0 R/S/Artwork/C/Block/Pg {page.xref} 0 R/K 0/Alt(Image)>>")
    doc.xref_set_key(page.xref, "StructParents", "0")
    doc.xref_set_key(doc.pdf_catalog(), "StructTreeRoot", f"{root} 0 R")
    doc.xref_set_key(doc.pdf_catalog(), "MarkInfo", "<</Marked true>>")
    doc.xref_set_key(doc.pdf_catalog(), "Lang", "(en-US)")
    return root, parent, item


def field(doc):
    widget = pymupdf.Widget()
    widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    widget.field_name = "Comment"
    widget.field_value = "Read me"
    widget.rect = pymupdf.Rect(20, 145, 220, 180)
    page = doc[0]
    page.add_widget(widget)
    return next(page.widgets()).xref


def generate(folder):
    folder.mkdir(exist_ok=True)
    for case in ("plain", "tagged", "attachment", "form", "navigation", "flate", "object-stream", "unsafe"):
        path = folder / (case + ".pdf")
        make_pdf(path)
        with pymupdf.open(path) as doc:
            if case == "tagged":
                tag(doc)
            elif case == "attachment":
                doc.embfile_add("notes.txt", b"Retain every byte.\n" * 100)
            elif case == "form":
                field(doc)
            elif case == "navigation":
                page = doc[0]
                page.insert_link({"kind": pymupdf.LINK_URI, "uri": "https://example.com/",
                                  "from": pymupdf.Rect(10, 30, 140, 45)})
                page.add_text_annot((20, 150), "Keep me")
                doc.add_ocg("Notes", on=False)
                doc.xref_set_key(doc.pdf_catalog(), "AcroForm", "<</Fields[]>>")
                doc.xref_set_key(doc.pdf_catalog(), "OpenAction", f"[{page.xref} 0 R/Fit]")
            elif case == "unsafe":
                doc.xref_set_key(doc.pdf_catalog(), "OpenAction", "<</S/JavaScript/JS()>>")
            elif case == "flate":
                ref = doc[0].get_contents()[0]
                doc.update_stream(ref, zlib.compress(doc.xref_stream(ref), 1), compress=False)
                doc.xref_set_key(ref, "Filter", "[/FlateDecode]")
            if case == "object-stream":
                doc.save(folder / "packed.pdf", use_objstms=1)
            else:
                doc.saveIncr()
        if case == "object-stream":
            path.unlink()


if __name__ == "__main__":
    generate(Path(sys.argv[1]))
