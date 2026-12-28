"""Synthetic drawing shared by the two packaged application checks."""

from random import Random


def make_vector_pdf(path):
    import pymupdf

    random = Random(415)
    with pymupdf.open() as doc:
        page = doc.new_page(width=300, height=300)
        page.set_cropbox(pymupdf.Rect(15, 15, 285, 285))
        page.insert_text((20, 30), "Searchable caption")
        caption = page.read_contents()
        shapes = [b"q .4 .6 .7 rg 50 50 130 130 re f"]
        for _ in range(2800):
            x, y = random.uniform(50, 175), random.uniform(50, 175)
            shapes.append(f".4 .6 {random.uniform(.65, .72):.4f} rg {x:.4f} {y:.4f} 4 4 re f".encode())
        shapes.append(b"Q")
        doc.update_stream(page.get_contents()[0], b"\n".join(shapes) + b"\n" + caption)
        doc.save(path)
