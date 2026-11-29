"""
Drawing on pages: text, pictures and shapes, in any script.

What is to be drawn is laid out as a small HTML page the size of the page as
the reader sees it, made into a PDF by WeasyPrint, and laid over (or under) the
real page. Laying text out in HTML is what makes Nepali come out right: its
vowel signs and joined letters need shaping, which drawing letter by letter
does not do.
"""

import base64
import html
import io

import pikepdf
from PIL import Image, ImageOps

from .common import MAX_PIXELS, place_form, shown_matrix, shown_size
from .errors import ToolError
from .registry import COLOR

FONTS = {
    "sans": "'Noto Sans','Noto Sans Devanagari','DejaVu Sans',sans-serif",
    "serif": "'Noto Serif','Noto Serif Devanagari','DejaVu Serif',serif",
    "mono": "'Noto Sans Mono','DejaVu Sans Mono','Noto Sans Devanagari',monospace",
}


def color(value, fallback="#000000"):
    return value if isinstance(value, str) and COLOR.match(value) else fallback


def esc(text):
    return html.escape(str(text or ""), quote=True)


def picture_uri(data, max_side=2400):
    """A picture, decoded and written again, as a data: address."""
    image = load_image(data)
    if max(image.size) > max_side:
        image.thumbnail((max_side, max_side))
    buffer = io.BytesIO()
    image.convert("RGBA").save(buffer, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


def load_image(data, name="The picture"):
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        image = Image.open(io.BytesIO(data) if isinstance(data, bytes) else data)
        if image.size[0] * image.size[1] > MAX_PIXELS:
            raise ToolError(f"{name} is too large.")
        image.load()
        return ImageOps.exif_transpose(image)
    except ToolError:
        raise
    except Exception:
        raise ToolError(f"{name} could not be read as an image.")


def html_to_pages(sections):
    """[(width, height, body html)] in points -> an open pikepdf.Pdf, a page for each."""
    from weasyprint import HTML

    rules, bodies = [], []
    for i, (w, h, body) in enumerate(sections):
        rules.append(f"@page p{i} {{ size: {w:.3f}pt {h:.3f}pt; margin: 0 }}")
        bodies.append(f'<section style="page:p{i};width:{w:.3f}pt;height:{h:.3f}pt">{body}</section>')
    document = (
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        "*{margin:0;padding:0;box-sizing:border-box}"
        "section{position:relative;overflow:hidden;break-after:page}"
        "section:last-child{break-after:auto}"
        f"body{{font-family:{FONTS['sans']};line-height:1.3}}"
        ".b{position:absolute}" + "".join(rules) + "</style></head><body>" + "".join(bodies) + "</body></html>"
    )
    data = HTML(string=document, url_fetcher=fetcher()).write_pdf()
    return pikepdf.open(io.BytesIO(data))


def fetcher():
    """Fetches data: addresses and nothing else."""
    from weasyprint.urls import URLFetcher

    return URLFetcher(allowed_protocols={"data"}, allow_redirects=False)


def stamp(pdf, drawings, under=False, blend=None):
    """Lay drawings over (or under) pages. `drawings`: {page index: body html}."""
    if not drawings:
        return
    order = sorted(drawings)
    sections = [(*shown_size(pdf.pages[i]), drawings[i]) for i in order]
    with html_to_pages(sections) as made:
        if len(made.pages) < len(order):
            raise ToolError("The page could not be drawn.")
        for n, index in enumerate(order):
            form = pdf.copy_foreign(made.pages[n].as_form_xobject())
            place_form(pdf, pdf.pages[index], form, shown_matrix(pdf.pages[index]), under, blend)


def box(x, y, w, h, inner="", style=""):
    """An absolutely placed box; x, y, w, h in points from the top left."""
    return f'<div class="b" style="left:{x:.2f}pt;top:{y:.2f}pt;width:{w:.2f}pt;height:{h:.2f}pt;{style}">{inner}</div>'


NO_WIDTH = set("\u0900\u0901\u0902\u0941\u0942\u0943\u0944\u0945\u0946\u0947\u0948\u094d\u0981\u09c1\u09c2\u09c3\u09c4\u09cd")


def text_width(text, size):
    """About how wide text is, in points: near enough to choose a size that fits."""
    wide = 0.0
    for letter in text:
        if letter in NO_WIDTH:
            continue
        if 0x0900 <= ord(letter) <= 0x09FF:
            wide += 0.56
        elif letter in "iljtfrI.,;:'|!()[] ":
            wide += 0.3
        elif letter in "mwMW%@":
            wide += 0.88
        else:
            wide += 0.66 if letter.isupper() else 0.56
    return wide * size
