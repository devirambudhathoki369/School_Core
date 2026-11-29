"""Watermark, page numbers, edit, sign: tools that draw on pages."""

import math

from .common import open_pdf, out_path, parse_pages, save_pdf, shown_size
from .errors import ToolError
from .overlay import FONTS, box, color, esc, picture_uri, stamp

MM = 72 / 25.4
PLACES = {
    "top-left": (0, 0), "top": (0.5, 0), "top-right": (1, 0),
    "left": (0, 0.5), "center": (0.5, 0.5), "right": (1, 0.5),
    "bottom-left": (0, 1), "bottom": (0.5, 1), "bottom-right": (1, 1),
}


def watermark(ctx, sources, options):
    picture = None
    if options["kind"] == "image":
        if not ctx.assets:
            raise ToolError("Choose the picture to stamp.")
        picture = picture_uri(ctx.assets[0].path.read_bytes())
    elif not (options.get("text") or "").strip():
        raise ToolError("Write the text to stamp.")
    for n, source in enumerate(sources):
        ctx.progress(n, len(sources), f"Stamping {source.name}")
        with open_pdf(source) as pdf:
            chosen = sorted(set(parse_pages(options.get("pages"), len(pdf.pages))))
            drawings = {i: watermark_html(shown_size(pdf.pages[i]), options, picture) for i in chosen}
            stamp(pdf, drawings, under=options.get("layer") == "under")
            save_pdf(pdf, out_path(ctx, f"{source.stem} watermarked", "pdf"))


def watermark_html(size, options, picture):
    w, h = size
    angle = -float(options.get("angle") or 0)
    opacity = max(5, min(100, options.get("opacity") or 30)) / 100
    if picture:
        wide = w * max(5, min(100, options.get("scale") or 40)) / 100
        inner = f'<img src="{picture}" style="width:{wide:.1f}pt;display:block">'
    else:
        weight = "font-weight:700;" if options.get("bold") else ""
        slant = "font-style:italic;" if options.get("italic") else ""
        size_pt = max(6, min(200, options.get("size") or 60))
        lines = "<br>".join(esc(line) for line in options["text"].splitlines() if line.strip())
        inner = (
            f'<div style="font-family:{FONTS[options.get("font") or "sans"]};font-size:{size_pt}pt;{weight}{slant}'
            f'color:{color(options.get("color"), "#6b7280")};white-space:nowrap;text-align:center;line-height:1.25">{lines}</div>'
        )
    turned = f"transform:rotate({angle:.1f}deg)"
    if options.get("tile"):
        step_x = max(140, w / 2.4)
        step_y = max(110, h / 4.5)
        cells = []
        for row in range(math.ceil(h / step_y)):
            for col in range(math.ceil(w / step_x)):
                cells.append(
                    f'<div class="b" style="left:{col * step_x:.1f}pt;top:{row * step_y:.1f}pt;width:{step_x:.1f}pt;height:{step_y:.1f}pt;'
                    f'display:flex;align-items:center;justify-content:center;opacity:{opacity}"><div style="{turned}">{inner}</div></div>'
                )
        return "".join(cells)
    px, py = PLACES[options.get("place") or "center"]
    flex = {0: "flex-start", 0.5: "center", 1: "flex-end"}
    return box(
        24, 24, w - 48, h - 48, f'<div style="{turned}">{inner}</div>',
        f"display:flex;align-items:{flex[py]};justify-content:{flex[px]};opacity:{opacity}",
    )


# --- page numbers ------------------------------------------------------------

NEPALI_DIGITS = str.maketrans("0123456789", "०१२३४५६७८९")


def roman(number):
    out = ""
    for value, letters in ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"),
                           (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        while number >= value:
            out, number = out + letters, number - value
    return out


def numeral(number, kind):
    if kind == "nepali":
        return str(number).translate(NEPALI_DIGITS)
    if kind == "roman":
        return roman(number) or "0"
    return str(number)


def page_numbers(ctx, sources, options):
    layout = options.get("format") or "{n}"
    if "{n}" not in layout:
        raise ToolError("The format needs {n}, where the page's number goes.")
    for n, source in enumerate(sources):
        ctx.progress(n, len(sources), f"Numbering {source.name}")
        with open_pdf(source) as pdf:
            chosen = sorted(set(parse_pages(options.get("pages"), len(pdf.pages))))
            first = options.get("first", 1)
            total = first + len(chosen) - 1
            drawings = {}
            for k, i in enumerate(chosen):
                text = layout.replace("{n}", numeral(first + k, options["numerals"])).replace("{total}", numeral(total, options["numerals"]))
                place = options["place"]
                if options.get("mirror") and k % 2 and "left" in place + "right" and place not in ("top", "bottom"):
                    place = place.replace("left", "#").replace("right", "left").replace("#", "right")
                drawings[i] = number_html(shown_size(pdf.pages[i]), text, place, options)
            stamp(pdf, drawings)
            save_pdf(pdf, out_path(ctx, f"{source.stem} numbered", "pdf"))


def number_html(size, text, place, options):
    w, h = size
    margin = max(0, options.get("margin") or 10) * MM
    px, py = PLACES[place]
    align = {0: "left", 0.5: "center", 1: "right"}[px]
    points = max(5, min(60, options.get("size") or 10))
    high = points * 1.6
    top = margin if py == 0 else h - margin - high
    weight = "font-weight:700;" if options.get("bold") else ""
    return box(
        margin, top, w - 2 * margin, high, esc(text),
        f"font-family:{FONTS[options.get('font') or 'sans']};font-size:{points}pt;{weight}color:{color(options.get('color'))};"
        f"text-align:{align};line-height:{high}pt;white-space:nowrap",
    )


# --- edit and sign -----------------------------------------------------------


def edit(ctx, sources, options):
    source = sources[0]
    elements = options.get("elements")
    if not isinstance(elements, list) or not elements:
        raise ToolError("Add something to a page first.")
    if len(elements) > 1500:
        raise ToolError("That is too much to add at once.")
    with open_pdf(source) as pdf:
        stamp_elements(ctx, pdf, elements)
        save_pdf(pdf, out_path(ctx, f"{source.stem} edited", "pdf"))


def sign(ctx, sources, options):
    source = sources[0]
    elements = options.get("elements")
    if not isinstance(elements, list) or not any(e.get("type") == "image" for e in elements if isinstance(e, dict)):
        raise ToolError("Place your signature on a page first.")
    with open_pdf(source) as pdf:
        if pdf.Root.get("/AcroForm") is not None and int(pdf.Root.AcroForm.get("/SigFlags", 0)) & 1:
            ctx.note("This file carried a digital signature, which any change makes invalid.")
        stamp_elements(ctx, pdf, elements)
        save_pdf(pdf, out_path(ctx, f"{source.stem} signed", "pdf"))


def stamp_elements(ctx, pdf, elements):
    """
    Everything placed, in the order it was placed. A highlighter darkens what is
    under it instead of covering it, so each run of highlights is laid on by
    itself, mixed with the page.
    """
    runs = []
    for element in elements:
        marker = isinstance(element, dict) and element.get("type") == "highlight"
        if not runs or runs[-1][0] != marker:
            runs.append((marker, []))
        runs[-1][1].append(element)
    if len(runs) > 40:
        # highlights first, then the rest: the same page, far fewer layers
        runs = [(True, [e for m, es in runs if m for e in es]), (False, [e for m, es in runs if not m for e in es])]
    drawn = [(marker, draw_elements(ctx, pdf, some)) for marker, some in runs]
    if not any(pages for _, pages in drawn):
        raise ToolError("Nothing was placed on a page of this file.")
    for marker, pages in drawn:
        stamp(pdf, pages, blend="Multiply" if marker else None)


def draw_elements(ctx, pdf, elements):
    pages, pictures = {}, {}
    for element in elements:
        if not isinstance(element, dict):
            raise ToolError("Something on the page could not be read.")
        try:
            index = int(element.get("page", 0))
            if not 0 <= index < len(pdf.pages):
                continue
            size = shown_size(pdf.pages[index])
            pages.setdefault(index, []).append(element_html(ctx, element, size, pictures))
        except (TypeError, ValueError, KeyError):
            raise ToolError("Something on the page could not be read.")
    return {i: "".join(parts) for i, parts in pages.items()}


def number(value, low, high, fallback=0.0):
    value = float(fallback if value is None else value)
    if not math.isfinite(value):
        raise ValueError
    return max(low, min(high, value))


def element_html(ctx, e, size, pictures):
    w, h = size
    kind = e.get("type")
    opacity = number(e.get("opacity"), 0.05, 1, 1)
    if kind == "path":
        return path_html(e, size, opacity)
    x, y = number(e.get("x"), -1, 2) * w, number(e.get("y"), -1, 2) * h
    bw, bh = number(e.get("w"), 0, 2) * w, number(e.get("h"), 0, 2) * h
    turn = number(e.get("rotate"), -360, 360)
    extra = f"opacity:{opacity:.2f};" + (f"transform:rotate({turn:.1f}deg);" if turn else "")
    if kind == "text":
        points = number(e.get("size"), 3, 300, 12)
        style = (
            f"font-family:{FONTS.get(e.get('font'), FONTS['sans'])};font-size:{points:.1f}pt;line-height:1.3;"
            f"color:{color(e.get('color'))};text-align:{e.get('align') if e.get('align') in ('center', 'right') else 'left'};"
            f"font-weight:{700 if e.get('bold') else 400};font-style:{'italic' if e.get('italic') else 'normal'};"
            f"text-decoration:{'underline' if e.get('underline') else 'none'};white-space:pre-wrap;overflow-wrap:break-word;"
        )
        if e.get("background"):
            style += f"background:{color(e['background'], '#ffffff')};"
        return box(x, y, bw, bh, esc(str(e.get("text") or "")[:5000]), style + extra)
    if kind == "image":
        n = int(e.get("asset", -1))
        if not 0 <= n < len(ctx.assets):
            raise ToolError("A picture is missing.")
        if n not in pictures:
            pictures[n] = picture_uri(ctx.assets[n].path.read_bytes())
        return box(x, y, bw, bh, f'<img src="{pictures[n]}" style="width:{bw:.2f}pt;height:{bh:.2f}pt;display:block">', extra)
    if kind in ("rect", "ellipse", "line", "arrow", "highlight", "whiteout"):
        return shape_html(kind, e, x, y, bw, bh, extra)
    if kind in ("check", "cross"):
        d = "M3 13 L9 19 L21 5" if kind == "check" else "M4 4 L20 20 M20 4 L4 20"
        mark = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{bw:.2f}pt" height="{bh:.2f}pt" viewBox="0 0 24 24" preserveAspectRatio="none">'
            f'<path d="{d}" fill="none" stroke="{color(e.get("color"))}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>'
        )
        return box(x, y, bw, bh, mark, extra)
    raise ToolError("Something on the page could not be read.")


def shape_html(kind, e, x, y, w, h, extra):
    stroke = number(e.get("stroke"), 0, 40, 1.5)
    line = color(e.get("color"))
    fill = color(e.get("fill"), "") if e.get("fill") else "none"
    if kind == "highlight":
        return box(x, y, w, h, "", f"background:{color(e.get('color'), '#fde047')};" + extra)
    if kind == "whiteout":
        return box(x, y, w, h, "", "background:#ffffff;" + extra)
    half = stroke / 2
    pad = stroke * 2 + 8
    vw, vh = w + 2 * pad, h + 2 * pad
    if kind == "rect":
        shape = f'<rect x="{pad + half:.2f}" y="{pad + half:.2f}" width="{max(0, w - stroke):.2f}" height="{max(0, h - stroke):.2f}" fill="{fill}" stroke="{line}" stroke-width="{stroke:.2f}"/>'
    elif kind == "ellipse":
        shape = f'<ellipse cx="{pad + w / 2:.2f}" cy="{pad + h / 2:.2f}" rx="{max(0, (w - stroke) / 2):.2f}" ry="{max(0, (h - stroke) / 2):.2f}" fill="{fill}" stroke="{line}" stroke-width="{stroke:.2f}"/>'
    else:
        # a line runs corner to corner; `flip` says which pair, `back` which end has the arrow
        ax, ay, bx, by = (pad, pad, pad + w, pad + h) if not e.get("flip") else (pad, pad + h, pad + w, pad)
        if e.get("back"):
            ax, ay, bx, by = bx, by, ax, ay
        shape = f'<line x1="{ax:.2f}" y1="{ay:.2f}" x2="{bx:.2f}" y2="{by:.2f}" stroke="{line}" stroke-width="{stroke:.2f}" stroke-linecap="round"/>'
        if kind == "arrow":
            angle = math.atan2(by - ay, bx - ax)
            head = max(7, stroke * 4)
            pts = [(bx - head * math.cos(angle + s * 0.45), by - head * math.sin(angle + s * 0.45)) for s in (1, -1)]
            shape += f'<path d="M{pts[0][0]:.2f} {pts[0][1]:.2f} L{bx:.2f} {by:.2f} L{pts[1][0]:.2f} {pts[1][1]:.2f}" fill="none" stroke="{line}" stroke-width="{stroke:.2f}" stroke-linecap="round" stroke-linejoin="round"/>'
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{vw:.2f}pt" height="{vh:.2f}pt" viewBox="0 0 {vw:.2f} {vh:.2f}">{shape}</svg>'
    return box(x - pad, y - pad, vw, vh, svg, extra)


def path_html(e, size, opacity):
    w, h = size
    points = e.get("points")
    if not isinstance(points, list) or len(points) < 2 or len(points) > 20000:
        raise ToolError("A drawing could not be read.")
    places = [(number(p[0], -1, 2) * w, number(p[1], -1, 2) * h) for p in points]
    d = f"M{places[0][0]:.2f} {places[0][1]:.2f}"
    for (ax, ay), (bx, by) in zip(places[1:], places[2:] + places[-1:]):
        d += f" Q{ax:.2f} {ay:.2f} {(ax + bx) / 2:.2f} {(ay + by) / 2:.2f}"
    stroke = number(e.get("stroke"), 0.2, 40, 2)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.2f}pt" height="{h:.2f}pt" viewBox="0 0 {w:.2f} {h:.2f}">'
        f'<path d="{d}" fill="none" stroke="{color(e.get("color"))}" stroke-width="{stroke:.2f}" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    return box(0, 0, w, h, svg, f"opacity:{opacity:.2f};")


