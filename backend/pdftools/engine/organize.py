"""Merge, split, organize, rotate, crop: tools that move pages about."""

import math

import pikepdf

from .common import (
    MAX_PAGES,
    open_pdf,
    out_path,
    page_rotation,
    parse_pages,
    save_pdf,
    shown_rect_to_pdf,
    shown_size,
)
from .errors import ToolError


def merge(ctx, sources, options):
    if len(sources) < 2:
        raise ToolError("Choose at least two files to merge.")
    bookmarks = []
    with pikepdf.new() as out:
        forms = 0
        for i, source in enumerate(sources):
            ctx.progress(i, len(sources), f"Adding {source.name}")
            with open_pdf(source) as pdf:
                if len(out.pages) + len(pdf.pages) > MAX_PAGES:
                    raise ToolError(f"The merged file would have more than {MAX_PAGES} pages.")
                bookmarks.append((source.stem, len(out.pages)))
                if "/AcroForm" in pdf.Root and len(pdf.Root.AcroForm.get("/Fields", [])):
                    forms += 1
                    # A field kept by name in two files would become one field;
                    # what was typed is drawn onto the page instead.
                    flatten(pdf)
                out.pages.extend(pdf.pages)
                if options.get("blank_between") and len(out.pages) % 2 and i < len(sources) - 1:
                    out.add_blank_page(page_size=shown_size(out.pages[-1]))
        if forms:
            ctx.note("Filled-in form fields were kept as plain text.")
        if options.get("bookmarks", True):
            with out.open_outline() as outline:
                outline.root.extend(pikepdf.OutlineItem(title, page) for title, page in bookmarks)
        save_pdf(out, out_path(ctx, options.get("name") or f"{sources[0].stem} merged", "pdf"))


def flatten(pdf):
    try:
        pdf.generate_appearance_streams()
        pdf.flatten_annotations("all")
    except Exception:
        pass
    if "/AcroForm" in pdf.Root:
        del pdf.Root["/AcroForm"]


def copy_pages(pdf, indexes):
    out = pikepdf.new()
    for i in indexes:
        out.pages.append(pdf.pages[i])
    only_what_is_used(out)
    return out


def only_what_is_used(pdf):
    """
    Many programs give every page of a document one shared list of all its
    pictures and fonts, so a page taken out of it would bring every picture along.
    """
    pdf.remove_unreferenced_resources()


def split(ctx, sources, options):
    source = sources[0]
    with open_pdf(source) as pdf:
        total = len(pdf.pages)
        mode = options["mode"]
        if mode == "each":
            groups = [[i] for i in range(total)]
        elif mode == "every":
            size = options["every"]
            groups = [list(range(i, min(i + size, total))) for i in range(0, total, size)]
        elif mode == "extract":
            groups = [parse_pages(options["pages"], total, default_all=False)]
        elif mode == "size":
            groups = by_size(ctx, pdf, options["megabytes"] * 1024 * 1024)
        else:
            groups = []
            for part in (options["pages"] or "").replace("\n", ";").split(";"):
                if part.strip():
                    groups.append(parse_pages(part, total, default_all=False))
            if len(groups) == 1 and "," in (options["pages"] or ""):
                # "1-3, 4-6": each range is a file of its own
                groups = [parse_pages(p, total, default_all=False) for p in options["pages"].split(",") if p.strip()]
        groups = [g for g in groups if g]
        if not groups:
            raise ToolError("Say which pages to take, like 1-3, 5.")
        if len(groups) > 500:
            raise ToolError("That would make more than 500 files.")
        width = len(str(total))
        for n, group in enumerate(groups):
            ctx.progress(n, len(groups), f"File {n + 1} of {len(groups)}")
            first, last = group[0] + 1, group[-1] + 1
            if mode == "extract":
                label = "selected pages"
            else:
                label = f"page {first:0{width}d}" if len(group) == 1 else f"pages {first:0{width}d}-{last:0{width}d}"
            with copy_pages(pdf, group) as part:
                save_pdf(part, out_path(ctx, f"{source.stem} {label}", "pdf"))


def by_size(ctx, pdf, most):
    """Runs of pages, each saving to at most `most` bytes: the longest run that fits, found by halving."""
    total, groups, start, guess = len(pdf.pages), [], 0, 8

    def size(first, last):
        with copy_pages(pdf, range(first, last)) as part:
            path = ctx.scratch(".pdf")
            save_pdf(part, path)
            found = path.stat().st_size
            path.unlink()
            return found

    while start < total:
        ctx.progress(start, total, f"Measuring page {start + 1} of {total}")
        # `fits` is known to fit, `over` is known not to
        fits, over, trial = start, total + 1, min(total, start + guess)
        while True:
            if size(start, trial) <= most:
                fits = trial
                if trial == total:
                    break
                trial = min(total, start + 2 * (trial - start)) if over > total else (fits + over) // 2
            else:
                over = trial
                trial = (fits + over) // 2
            if over - fits <= 1 or trial <= start:
                break
        if fits == start:
            ctx.note(f"Page {start + 1} alone is bigger than the size asked for.")
            fits = start + 1
        groups.append(list(range(start, fits)))
        guess, start = max(1, fits - start), fits
    return groups


def organize(ctx, sources, options):
    """Pages in a new order: [{"file": 0, "page": 3, "rotate": 90} | {"blank": true}]."""
    plan = options["pages"]
    if not isinstance(plan, list) or not plan:
        raise ToolError("Keep at least one page.")
    if len(plan) > MAX_PAGES:
        raise ToolError(f"The most a file can have here is {MAX_PAGES} pages.")
    opened = []
    try:
        for source in sources:
            manager = open_pdf(source)
            opened.append((manager, manager.__enter__()))
        with pikepdf.new() as out:
            size = shown_size(opened[0][1].pages[0])
            for n, item in enumerate(plan):
                ctx.progress(n, len(plan), f"Page {n + 1} of {len(plan)}")
                if not isinstance(item, dict):
                    raise ToolError("The page list could not be read.")
                if item.get("blank"):
                    out.add_blank_page(page_size=size)
                    continue
                try:
                    pdf = opened[int(item.get("file", 0))][1]
                    page = pdf.pages[_index(item.get("page"))]
                except (IndexError, TypeError, ValueError):
                    raise ToolError("The page list names a page that is not there.")
                out.pages.append(page)
                turn = int(item.get("rotate") or 0) % 360
                if turn:
                    out.pages[-1].rotate(turn // 90 * 90, relative=True)
                size = shown_size(out.pages[-1])
            only_what_is_used(out)
            save_pdf(out, out_path(ctx, f"{sources[0].stem} organized", "pdf"))
    finally:
        for manager, _ in opened:
            manager.__exit__(None, None, None)


def _index(value):
    number = int(value)
    if number < 0:
        raise ValueError
    return number


def rotate(ctx, sources, options):
    turn = int(options["angle"])
    for n, source in enumerate(sources):
        ctx.progress(n, len(sources), f"Turning {source.name}")
        with open_pdf(source) as pdf:
            chosen = parse_pages(options.get("pages"), len(pdf.pages))
            if options.get("which") in ("portrait", "landscape"):
                wide = options["which"] == "landscape"
                chosen = [i for i in chosen if (shown_size(pdf.pages[i])[0] > shown_size(pdf.pages[i])[1]) == wide]
            for i in set(chosen):
                pdf.pages[i].rotate(turn, relative=True)
            save_pdf(pdf, out_path(ctx, f"{source.stem} rotated", "pdf"))


def crop(ctx, sources, options):
    source = sources[0]
    with open_pdf(source) as pdf:
        chosen = parse_pages(options.get("pages"), len(pdf.pages))
        area = read_area(options.get("area")) if options["mode"] == "area" else None
        trim = [options.get(k) or 0 for k in ("top", "right", "bottom", "left")]
        for i in set(chosen):
            page = pdf.pages[i]
            w, h = shown_size(page)
            if options["mode"] == "content":
                fractions = content_area(source, i, page, options.get("margin") or 0)
            elif area:
                fractions = area
            else:
                mm = 72 / 25.4
                fractions = (
                    trim[3] * mm / w,
                    trim[0] * mm / h,
                    1 - (trim[1] + trim[3]) * mm / w,
                    1 - (trim[0] + trim[2]) * mm / h,
                )
            x, y, cw, ch = fractions
            x, y = max(0.0, x), max(0.0, y)
            cw, ch = min(cw, 1 - x), min(ch, 1 - y)
            if cw * w < 10 or ch * h < 10:
                raise ToolError("That leaves almost nothing of the page. Choose a bigger area.")
            rect = [round(v, 3) for v in shown_rect_to_pdf(page, x, y, cw, ch)]
            page.cropbox = rect
            for key in ("/TrimBox", "/BleedBox", "/ArtBox"):
                if key in page.obj:
                    del page.obj[key]
            if options.get("discard", True):
                page.mediabox = rect
        if options.get("discard", True):
            ctx.note("What was outside the area is hidden, not erased. To erase something for good, use Redact PDF.")
        save_pdf(pdf, out_path(ctx, f"{source.stem} cropped", "pdf"))


def read_area(raw):
    try:
        area = tuple(float(raw[k]) for k in ("x", "y", "w", "h"))
    except (KeyError, TypeError, ValueError, IndexError):
        raise ToolError("Draw the area to keep.")
    if not all(math.isfinite(v) for v in area):
        raise ToolError("Draw the area to keep.")
    return area


def content_area(source, index, page, margin_mm):
    """The shown page's printed part, as fractions."""
    import pypdfium2
    from PIL import Image, ImageChops

    document = pypdfium2.PdfDocument(str(source.path))
    try:
        image = document[index].render(scale=1, draw_annots=True).to_pil().convert("RGB")
    finally:
        document.close()
    found = ImageChops.difference(image, Image.new("RGB", image.size, image.getpixel((0, 0)))).convert("L")
    found = found.point(lambda v: 255 if v > 12 else 0).getbbox()
    if not found:
        return 0, 0, 1, 1
    iw, ih = image.size
    w, h = shown_size(page)
    mx, my = margin_mm * 72 / 25.4 / w, margin_mm * 72 / 25.4 / h
    x0, y0 = max(0, found[0] / iw - mx), max(0, found[1] / ih - my)
    x1, y1 = min(1, found[2] / iw + mx), min(1, found[3] / ih + my)
    return x0, y0, x1 - x0, y1 - y0


def info(ctx, sources, options):
    """What a screen needs before it opens an editor: page sizes and counts."""
    files = []
    for source in sources:
        with open_pdf(source) as pdf:
            files.append(
                {
                    "name": source.name,
                    "pages": [
                        {"w": round(shown_size(p)[0], 2), "h": round(shown_size(p)[1], 2), "r": page_rotation(p)}
                        for p in pdf.pages
                    ],
                }
            )
    ctx.data["files"] = files
